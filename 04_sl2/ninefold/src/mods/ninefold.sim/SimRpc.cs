using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Linq;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Text.Json;
using System.IO;
using System.Text.Json.Nodes;
using System.Threading;
using System.Threading.Tasks;
using Godot;
using MegaCrit.Sts2.Core.Combat;
using MegaCrit.Sts2.Core.Commands;
using MegaCrit.Sts2.Core.Entities.Cards;
using MegaCrit.Sts2.Core.Entities.Creatures;
using MegaCrit.Sts2.Core.Entities.Players;
using MegaCrit.Sts2.Core.GameActions;
using MegaCrit.Sts2.Core.GameActions.Multiplayer;
using MegaCrit.Sts2.Core.Helpers;
using MegaCrit.Sts2.Core.Logging;
using MegaCrit.Sts2.Core.Models;
using MegaCrit.Sts2.Core.Nodes;
using MegaCrit.Sts2.Core.Nodes.Debug;
using MegaCrit.Sts2.Core.Runs;

namespace Ninefold.Sim;

/// <summary>
/// Line-delimited JSON over loopback TCP. Worker thread only parses and enqueues;
/// every game API call happens in <see cref="Pump"/> on the main thread.
/// </summary>
public static class SimRpc
{
    private const string DeadlineField = "rpcDeadlineUnixMs";
    private static readonly TimeSpan MaxRequestWait = TimeSpan.FromSeconds(30);
    private static readonly Queue<WorkItem> Pending = new();

    private sealed class WorkItem(JsonObject request, TimeSpan timeout, Socket? peer)
    {
        private readonly long _queuedAt = Stopwatch.GetTimestamp();
        private int _claimedOrCanceled;
        internal JsonObject Request { get; } = request;
        internal TaskCompletionSource<string> Reply { get; } = new(TaskCreationOptions.RunContinuationsAsynchronously);

        internal TimeSpan Remaining => timeout - Stopwatch.GetElapsedTime(_queuedAt);
        internal void Cancel() => Interlocked.Exchange(ref _claimedOrCanceled, 1);

        internal bool TryDispatch()
        {
            if (Remaining <= TimeSpan.Zero || Interlocked.Exchange(ref _claimedOrCanceled, 1) != 0)
                return false;
            if (peer == null) return true;
            try { return !peer.Poll(0, SelectMode.SelectRead) || peer.Available != 0; }
            catch (SocketException) { return false; }
            catch (ObjectDisposedException) { return false; }
        }
    }

    private static string RequestTimedOut() => Ok(SimHost.Error("ERR_TIMEOUT", "Main-thread request timed out"));
    private static readonly object Gate = new();
    private static long _dispatchPausedUntil;
    internal static bool HoldResetForProbe { get; private set; }
    private static TcpListener? _listener;
    private static Thread? _acceptThread;
    private static volatile bool _running;
    private static SimNode? _pump;

    public static int Port { get; private set; }

    public static void Start(int port)
    {
        if (_running)
        {
            return;
        }

        _listener = new TcpListener(IPAddress.Loopback, port);
        _listener.Start();
        Port = ((IPEndPoint)_listener.LocalEndpoint).Port;
        _running = true;
        Log.Info("[ninefold] READY " + JsonSerializer.Serialize(new
        {
            pid = System.Environment.ProcessId, port = Port,
            launchId = SimHost.LaunchId, protocol = SimEntry.Protocol,
        }), 0);

        _acceptThread = new Thread(AcceptLoop) { IsBackground = true, Name = "ninefold-rpc" };
        _acceptThread.Start();

        SceneTree? tree = Engine.GetMainLoop() as SceneTree;
        if (tree?.Root == null)
        {
            Log.Warn("[ninefold] no scene tree; rpc will not pump", 0);
        }
        else
        {
            _pump = new SimNode();
            tree.Root.CallDeferred(Node.MethodName.AddChild, _pump);
            Log.Info("[ninefold] pump node queued", 0);
        }


    }

    public static void Stop()
    {
        _running = false;
        _pump = null;

        try
        {
            _listener?.Stop();
        }
        catch
        {
            // listener already gone
        }
    }

    private static void AcceptLoop()
    {
        while (_running)
        {
            TcpClient client;
            try
            {
                client = _listener!.AcceptTcpClient();
            }
            catch
            {
                return;
            }

            _ = Serve(client);
        }
    }

    private static async Task Serve(TcpClient client)
    {
        using (client)
        {
            try
            {
                using NetworkStream stream = client.GetStream();
                using StreamReader reader = new(stream, new UTF8Encoding(false));
                using StreamWriter writer = new(stream, new UTF8Encoding(false)) { AutoFlush = true };
                char[] buffer = new char[4096];
                StringBuilder input = new();
                int position = 0;
                int count = 0;
                while (_running)
                {
                    if (position == count)
                    {
                        count = await reader.ReadAsync(buffer.AsMemory()).ConfigureAwait(false);
                        position = 0;
                        if (count == 0) break;
                    }
                    int newline = Array.IndexOf(buffer, '\n', position, count - position);
                    int end = newline < 0 ? count : newline;
                    // Keep only one character beyond the cap so oversized lines can be rejected and drained.
                    int remaining = SimHudFeed.MaxBytes + 1 - input.Length;
                    input.Append(buffer, position, Math.Min(remaining, end - position));
                    position = newline < 0 ? count : newline + 1;
                    if (newline < 0) continue;
                    string line = input.ToString();
                    input.Clear();
                    if (line.Length > SimHudFeed.MaxBytes)
                    {
                        await writer.WriteLineAsync(Ok(SimHost.Error("ERR_INVALID_ACTION", "RPC line too large"))).ConfigureAwait(false);
                        continue;
                    }

                    JsonObject? request;
                    try { request = JsonNode.Parse(line) as JsonObject; }
                    catch (JsonException) { request = null; }

                    if (request == null)
                    {
                        await writer.WriteLineAsync(Ok(SimHost.Error("ERR_INVALID_ACTION", "Expected a JSON object"))).ConfigureAwait(false);
                        continue;
                    }

                    string? command;
                    try
                    {
                        command = SimHost.Text(request, "cmd");
                        if (command == "hud.push")
                        {
                            await writer.WriteLineAsync(Ok(SimHudFeed.Offer(request, line))).ConfigureAwait(false);
                            continue;
                        }
                    }
                    catch (ArgumentException)
                    {
                        await writer.WriteLineAsync(Ok(SimHost.Error("ERR_INVALID_ACTION", "Invalid JSON object"))).ConfigureAwait(false);
                        continue;
                    }

                    TimeSpan timeout = MaxRequestWait;
                    bool hasDeadline = request.ContainsKey(DeadlineField);
                    if (hasDeadline)
                    {
                        if (SimHost.Number<long>(request, DeadlineField) is not long deadline)
                        {
                            await writer.WriteLineAsync(Ok(SimHost.Error("ERR_INVALID_ACTION", "Invalid RPC deadline"))).ConfigureAwait(false);
                            continue;
                        }
                        double deadlineRemaining = deadline - (double)DateTimeOffset.UtcNow.ToUnixTimeMilliseconds();
                        if (deadlineRemaining <= 0)
                        {
                            await writer.WriteLineAsync(RequestTimedOut()).ConfigureAwait(false);
                            continue;
                        }
                        timeout = TimeSpan.FromMilliseconds(Math.Min(deadlineRemaining, MaxRequestWait.TotalMilliseconds));
                        // Transport metadata must not participate in action idempotency.
                        request.Remove(DeadlineField);
                    }
                    WorkItem item = new(request, timeout, hasDeadline ? client.Client : null);
                    bool queued;
                    lock (Gate)
                    {
                        queued = Pending.Count < 64;
                        if (queued) Pending.Enqueue(item);
                    }

                    string response;
                    try
                    {
                        response = queued
                            ? await item.Reply.Task.WaitAsync(TimeSpan.FromTicks(Math.Max(0, item.Remaining.Ticks))).ConfigureAwait(false)
                            : Ok(SimHost.Error("ERR_QUEUE_FULL", "Inbound queue is full"));
                    }
                    catch (TimeoutException)
                    {
                        item.Cancel();
                        response = RequestTimedOut();
                    }
                    await writer.WriteLineAsync(response).ConfigureAwait(false);
                }
            }
            catch (IOException) { }
            catch (SocketException) { }
        }
    }

    public static void Pump()
    {
        if (!SimHost.ShuttingDown)
        {
            SimHost.Tick();
            if (!SimHost.Resetting && SimHost.ResetError == null)
            {
                SimFlows.Tick();
                SimProtocol.Tick();
            }
        }
        for (int count = 0; count < 8 && Stopwatch.GetTimestamp() >= _dispatchPausedUntil; count++)
        {
            WorkItem? item;
            lock (Gate)
            {
                if (!Pending.TryDequeue(out item)) return;
            }

            if (!item.TryDispatch())
            {
                item.Reply.TrySetResult(RequestTimedOut());
                continue;
            }

            try
            {
                SimNativeInput.LegacyRpc = !SimHost.Strict && SimHost.AiOwnsWrites
                    && SimHost.Text(item.Request, "cmd") is string command && LegacyWrites.Contains(command);
                item.Reply.TrySetResult(Dispatch(item.Request));
            }
            catch (Exception ex)
            {
                Engine.TimeScale = 1;
                item.Reply.TrySetResult(Ok(SimHost.Error("ERR_INVALID_ACTION", ex.GetType().Name + ": " + ex.Message)));
                Log.Warn("[ninefold] rpc error: " + ex, 0);
            }
            finally
            {
                SimNativeInput.LegacyRpc = false;
            }
        }
    }

    private static readonly HashSet<string> LegacyWrites = new(StringComparer.Ordinal)
    {
        "act", "endturn", "reward.take", "reward.skip", "card.take", "card.skip",
        "map.go", "event.choose", "rest.choose", "act.proceed", "shop.buy", "shop.leave",
        "treasure.open", "select.take", "select.cancel", "potion.use", "potion.drop",
        "player.buff", "room.enter", "potion.give", "unlock.all", "screen.probe",
    };

    private static string Dispatch(JsonObject request)
    {
        string cmd = SimHost.Text(request, "cmd") ?? "";
        if (SimHost.ShuttingDown && cmd is not ("info" or "hello" or "ping" or "quit"))
            return Ok(SimHost.Error("ERR_HOST_SHUTTING_DOWN", "Host is shutting down"));
        if (SimHost.Strict && (LegacyWrites.Contains(cmd) || cmd is "state" or "probe.startup" or "probe.cleanup" or "probe.pause_dispatch" or "probe.hold_reset"))
            return Ok(SimHost.Error("ERR_DEBUG_DISABLED", "Command disabled in strict mode"));
        if (!SimHost.AiOwnsWrites && LegacyWrites.Contains(cmd))
            return Ok(SimHost.Error("ERR_CONTROL_OWNERSHIP", "AI does not own the run"));
        switch (cmd)
        {
            case "ping":
                return Ok(new JsonObject
                {
                    ["pong"] = true,
                    ["version"] = SimEntry.Version,
                    ["product"] = SimEntry.Product,
                    ["protocol"] = SimEntry.Protocol,
                });
            case "info":
            case "hello":
                return Ok(SimEntry.Describe());
            case "probe.hold_reset" when SimDeterminismProbe.Enabled:
                HoldResetForProbe = true;
                return Ok(SimProtocol.Done());
            case "probe.pause_dispatch" when SimDeterminismProbe.Enabled:
                _dispatchPausedUntil = Stopwatch.GetTimestamp() + Stopwatch.Frequency * 2;
                return Ok(SimProtocol.Done());
            case "probe.startup" when SimDeterminismProbe.Enabled:
                return Ok(SimDeterminismProbe.CaptureStartup());
            case "probe.cleanup" when SimDeterminismProbe.Enabled:
                return Ok(SimDeterminismProbe.ProbeCleanup(SimHost.Value<bool>(request, "afterAccept") == true));
            case "probe.viewer_scene" when !SimHost.Strict && SimDeterminismProbe.Enabled
                && DisplayServer.GetName() == "headless":
                return Ok(SimViewerSceneProbe.Run());
            case "probe.spire_status" when !SimHost.Strict && SimDeterminismProbe.Enabled
                && DisplayServer.GetName() == "headless":
                return Ok(Spire.SpireBridgeProbe.Status());
            case "probe.spire_event" when !SimHost.Strict && SimDeterminismProbe.Enabled
                && DisplayServer.GetName() == "headless":
                return Ok(Spire.SpireBridgeProbe.EventBoundary(SimHost.Value<bool>(request, "release") == true));
            case "probe.spire_relic" when !SimHost.Strict && SimDeterminismProbe.Enabled
                && DisplayServer.GetName() == "headless":
                return Ok(Spire.SpireBridgeProbe.RelicBoundary());
            case "probe.spire_refresh" when !SimHost.Strict && SimDeterminismProbe.Enabled
                && DisplayServer.GetName() == "headless":
                return Ok(Spire.SpireBridgeProbe.RefreshBoundary());
            case "probe.spire_unknown_draw" when !SimHost.Strict && SimDeterminismProbe.Enabled
                && DisplayServer.GetName() == "headless":
                return Ok(Spire.SpireBridgeProbe.UnknownDraw());
            case "probe.spire_pandora" when !SimHost.Strict && SimDeterminismProbe.Enabled
                && DisplayServer.GetName() == "headless":
                return Ok(Spire.SpireBridgeProbe.Pandora());
            case "probe.spire_selection" when !SimHost.Strict && SimDeterminismProbe.Enabled
                && DisplayServer.GetName() == "headless":
                return Ok(Spire.SpireBridgeProbe.Selection(SimHost.Text(request, "scenario")));
            case "probe.spire_empty_single" when !SimHost.Strict && SimDeterminismProbe.Enabled
                && DisplayServer.GetName() == "headless":
                return Ok(Spire.SpireBridgeProbe.EmptySingle());
            case "state":
                return Ok(SimState.Capture());
            case "start":
                return Ok(SimHost.Start(request));
            case "observe":
                if (request.ContainsKey("ackHudSeq"))
                {
                    JsonObject ack = SimHost.AckHud(request, "ackHudSeq");
                    if (SimHost.Value<bool>(ack, "ok") == false) return Ok(ack);
                }
                if (SimHost.Value<bool>(request, "controlOnly") == true)
                {
                    SimHost.LiveRun();
                    return Ok(SimHost.DescribeControl(SimProtocol.DescribeWindow(new JsonObject
                    {
                        ["runId"] = SimHost.RunId, ["hostPhase"] = SimHost.Phase,
                        ["hudControlEvents"] = JsonSerializer.SerializeToNode(SimHost.HudEvents()),
                        ["uiEvents"] = JsonSerializer.SerializeToNode(SimHost.DrainUiEvents()),
                    })));
                }
                if (request.ContainsKey("includeSpireFrame") && SimHost.Value<bool>(request, "includeSpireFrame") == null)
                    return Ok(SimHost.Error("ERR_INVALID_ACTION", "Expected boolean includeSpireFrame"));
                if (request.ContainsKey("spireFrameContract") && request["spireFrameContract"] is not JsonObject)
                    return Ok(SimHost.Error("ERR_INVALID_ACTION", "Expected object spireFrameContract"));
                return Ok(SimProtocol.Observe(SimHost.Value<bool>(request, "includeAudit") == true,
                    SimHost.Value<bool>(request, "includeSpireFrame") == true, request["spireFrameContract"] as JsonObject));
            case "hud.ack":
                return Ok(SimHost.AckHud(request, "seq"));
            case "hud.control":
                return Ok(SimHost.MatchesRunIfSupplied(request)
                    ? SimHost.QueueHudControl(SimHost.Text(request, "action"), SimHost.Number<double>(request, "scale"),
                        SimHost.Text(request, "pacing"))
                    : SimHost.Error("ERR_STALE_HUD_RUN", "HUD control does not belong to this run"));
            case "takeover.enter":
            case "takeover.exit":
                return Ok(SimHost.Takeover(cmd == "takeover.enter", request));
            case "submit":
                return Ok(SimProtocol.Submit(request));
            case "action.status":
                return Ok(SimProtocol.Status(request));
            case "speed.set":
                return Ok(SimProtocol.SetSpeed(request));
            case "window.mode":
                return Ok(SimHost.SetWindow(request));
            case "ui.view" when SimHost.Persistent && SimArenaLayout.Instance is { } arena:
                return Ok(arena.SetView(request));
            case "run.reset":
                return Ok(SimHost.RequestReset(request));
            case "run.abandon":
                return Ok(SimHost.MatchesRun(request) ? SimHost.Abandon() : SimHost.Error("ERR_STALE_RUN", "Run changed"));
            case "act":
                return Ok(PlayCard(request));
            case "endturn":
                return Ok(EndTurn());
            case "reward.list":
                return Ok(SimFlows.ListRewards());
            case "reward.take":
                return Ok(SimFlows.TakeRewardNow(Index(request)));
            case "reward.skip":
                return Ok(SimFlows.SkipRewards());
            case "card.take":
                return Ok(SimFlows.TakeCard(Index(request)));
            case "card.skip":
                return Ok(SimFlows.SkipCard());
            case "act.proceed":
                return Ok(SimFlows.ProceedAct(legacy: true));
            case "map.list":
                return Ok(SimFlows.ListMap(request["full"] is JsonValue full && full.TryGetValue(out bool requested) && requested));
            case "map.go":
                return Ok(SimFlows.GoTo(CoordCol(request), CoordRow(request)));
            case "event.list":
                return Ok(SimFlows.ListEvent());
            case "event.choose":
                return Ok(SimFlows.ChooseEvent(Index(request)));
            case "rest.list":
                return Ok(SimFlows.ListRest());
            case "rest.choose":
                return Ok(SimFlows.ChooseRestNow(Index(request)));
            case "player.buff":
                return Ok(Buff(request));
            case "screen.probe":
                return Ok(ProbeScreen(request));
            case "select.list":
                return Ok(SimFlows.ListSelect());
            case "select.take":
                return Ok(SimFlows.TakeSelect(Index(request), request["indices"] as JsonArray));
            case "select.cancel":
                return Ok(SimFlows.CancelSelect());
            case "shop.list":
                return Ok(SimFlows.ListShop());
            case "shop.buy":
                return Ok(SimFlows.BuyShop(Index(request)));
            case "shop.leave":
                return Ok(SimFlows.LeaveShop());
            case "treasure.open":
                return Ok(SimFlows.OpenTreasure());
            case "potion.list":
                return Ok(SimFlows.ListPotions());
            case "potion.use":
                return Ok(SimFlows.UsePotion(Slot(request), request["target"]?.GetValue<int>()));
            case "room.enter":
                return Ok(EnterRoom(request));
            case "potion.give":
                return Ok(GivePotion(request));
            case "potion.drop":
                return Ok(SimFlows.DropPotion(Slot(request)));
            case "unlock.all":
                return Ok(SimEntry.UnlockAllProgress());
            case "quit":
                SimEntry.RequestQuit();
                return Ok(new JsonObject { ["quitting"] = true });
            default:
                return new JsonObject { ["ok"] = false, ["error"] = "unknown cmd: " + cmd }.ToJsonString();
        }
    }

    /// <summary>Debug affordance so long acceptance runs reach act transitions.</summary>
    private static JsonObject Buff(JsonObject request)
    {
        Player? player = CurrentPlayer();
        if (player == null)
        {
            return new JsonObject { ["ok"] = false, ["error"] = "no player" };
        }

        int hp = request["hp"]?.GetValue<int>() ?? 0;
        int maxHp = request["maxHp"]?.GetValue<int>() ?? 0;
        int energy = request["energy"]?.GetValue<int>() ?? 0;
        int enemyHp = request["enemyHp"]?.GetValue<int>() ?? 0;
        int gold = request["gold"]?.GetValue<int>() ?? 0;
        try
        {
            Creature creature = player.Creature;
            if (maxHp > 0)
            {
                creature.SetMaxHpInternal(maxHp);
            }

            if (hp > 0)
            {
                creature.SetCurrentHpInternal(hp);
            }

            if (energy > 0 && player.PlayerCombatState != null)
            {
                player.PlayerCombatState.Energy = energy;
            }

            if (gold != 0)
            {
                player.Gold = Math.Max(0, player.Gold + gold);
            }

            if (enemyHp > 0)
            {
                foreach (Creature enemy in CombatManager.Instance?.DebugOnlyGetState()?.HittableEnemies
                                                   ?? Array.Empty<Creature>())
                {
                    enemy.SetCurrentHpInternal(enemyHp);
                }
            }

            return new JsonObject { ["ok"] = true, ["hp"] = creature.CurrentHp, ["maxHp"] = creature.MaxHp };
        }
        catch (Exception ex)
        {
            return new JsonObject { ["ok"] = false, ["error"] = ex.GetType().Name + ": " + ex.Message };
        }
    }

    private static JsonObject ProbeScreen(JsonObject request)
    {
        string path = request["path"]?.GetValue<string>() ?? "res://scenes/screens/card_selection/deck_transform_select_screen.tscn";
        JsonObject result = new() { ["path"] = path };
        try
        {
            Godot.PackedScene? scene = MegaCrit.Sts2.Core.Assets.PreloadManager.Cache.GetScene(path);
            result["scene"] = scene != null;
            if (scene != null)
            {
                Godot.Node node = scene.Instantiate();
                result["instantiated"] = node.GetType().Name;
            }
        }
        catch (Exception ex)
        {
            result["error"] = ex.GetType().Name + ": " + ex.Message;
        }

        return result;
    }

    private static JsonObject EnterRoom(JsonObject request)
    {
        RunManager? manager = RunManager.Instance;
        RunState? run = manager?.DebugOnlyGetState();
        if (manager == null || run == null)
        {
            return new JsonObject { ["ok"] = false, ["error"] = "no run" };
        }

        if (manager.IsChangingRooms)
        {
            return new JsonObject { ["ok"] = false, ["error"] = "already changing rooms" };
        }

        if (SimFlows.IsBooting(run))
        {
            return new JsonObject { ["ok"] = false, ["error"] = "run still booting" };
        }

        string? name = request["room"]?.GetValue<string>() ?? request["type"]?.GetValue<string>();
        if (!Enum.TryParse<MegaCrit.Sts2.Core.Rooms.RoomType>(name, ignoreCase: true, out MegaCrit.Sts2.Core.Rooms.RoomType type))
        {
            return new JsonObject { ["ok"] = false, ["error"] = "bad room type: " + name };
        }

        if (CombatManager.Instance?.IsInProgress == true)
        {
            return new JsonObject { ["ok"] = false, ["error"] = "finish the fight first" };
        }

        TaskHelper.RunSafely(manager.EnterRoomDebug(type));
        return new JsonObject { ["entering"] = type.ToString(), ["ok"] = true };
    }

    private static JsonObject GivePotion(JsonObject request)
    {
        Player? player = CurrentPlayer();
        if (player == null)
        {
            return new JsonObject { ["ok"] = false, ["error"] = "no player" };
        }

        string? id = request["id"]?.GetValue<string>();
        MegaCrit.Sts2.Core.Models.PotionModel? potion = MegaCrit.Sts2.Core.Models.ModelDb.AllPotions
            .FirstOrDefault(p => p.Id.Entry.Equals(id, StringComparison.OrdinalIgnoreCase))?.ToMutable();
        if (potion == null)
        {
            return new JsonObject { ["ok"] = false, ["error"] = "unknown potion: " + id };
        }

        TaskHelper.RunSafely(MegaCrit.Sts2.Core.Commands.PotionCmd.TryToProcure(potion, player));
        return new JsonObject { ["giving"] = potion.Id.Entry, ["ok"] = true };
    }

    private static int Index(JsonObject request)
    {
        return request["index"]?.GetValue<int>() ?? -1;
    }

    private static int Slot(JsonObject request)
    {
        return request["slot"]?.GetValue<int>() ?? -1;
    }

    private static int CoordCol(JsonObject request)
    {
        return request["col"]?.GetValue<int>() ?? -1;
    }

    private static int CoordRow(JsonObject request)
    {
        return request["row"]?.GetValue<int>() ?? -1;
    }

    private static string Ok(JsonObject payload)
    {
        // Handlers often return ok:false with an error; never overwrite that verdict.
        payload["ok"] ??= true;
        return payload.ToJsonString();
    }

    private static JsonObject PlayCard(JsonObject request)
    {
        Player? player = CurrentPlayer();
        PlayerCombatState? combatState = player?.PlayerCombatState;
        if (player == null || combatState == null)
        {
            return new JsonObject { ["ok"] = false, ["error"] = "not in combat" };
        }

        ActionExecutor? executor = RunManager.Instance?.ActionExecutor;
        if (executor != null && (executor.IsRunning || executor.CurrentlyRunningAction != null))
        {
            return new JsonObject { ["ok"] = false, ["error"] = "action busy" };
        }

        int index = request["index"]?.GetValue<int>() ?? -1;
        IReadOnlyList<CardModel> hand = combatState.Hand.Cards;
        if (index < 0 || index >= hand.Count)
        {
            return new JsonObject { ["ok"] = false, ["error"] = $"index out of range (hand={hand.Count})" };
        }

        CardModel card = hand[index];
        if (!card.CanPlay())
        {
            return new JsonObject { ["ok"] = false, ["error"] = "card not playable", ["id"] = card.Id.Entry };
        }

        int cost = card.EnergyCost.GetAmountToSpend();
        // Self / AllEnemy cards must be played with a null target, otherwise the action cancels.
        Creature? target = null;
        bool wantsTarget = card.TargetType is TargetType.AnyEnemy or TargetType.AnyAlly;
        int? targetIndex = wantsTarget ? request["target"]?.GetValue<int>() : null;
        if (targetIndex is int wanted)
        {
            CombatState? combat = CombatManager.Instance?.DebugOnlyGetState();
            List<Creature> pool = card.TargetType is TargetType.AnyAlly
                ? combat?.Allies.Where(a => a.IsAlive).ToList() ?? new List<Creature>()
                : combat?.HittableEnemies?.ToList() ?? new List<Creature>();
            if (wanted >= 0 && wanted < pool.Count)
            {
                target = pool[wanted];
            }
        }

        if (wantsTarget && target == null)
        {
            return new JsonObject { ["ok"] = false, ["error"] = "target required", ["id"] = card.Id.Entry };
        }

        if (!card.CanPlayTargeting(target))
            return SimHost.Error("ERR_INVALID_ACTION", "Invalid card target");
        RunManager.Instance!.ActionQueueSynchronizer.RequestEnqueue(new PlayCardAction(card, target));
        return new JsonObject { ["played"] = card.Id.Entry, ["index"] = index, ["cost"] = cost, ["ok"] = true };
    }

    private static JsonObject EndTurn()
    {
        Player? player = CurrentPlayer();
        if (player == null)
        {
            return new JsonObject { ["ok"] = false, ["error"] = "no player" };
        }

        if (CombatManager.Instance?.IsInProgress != true)
        {
            return new JsonObject { ["ok"] = false, ["error"] = "not in combat" };
        }

        ActionExecutor? executor = RunManager.Instance?.ActionExecutor;
        if (executor != null && (executor.IsRunning || executor.CurrentlyRunningAction != null))
        {
            return new JsonObject { ["ok"] = false, ["error"] = "action busy" };
        }

        int turn = player.PlayerCombatState?.TurnNumber ?? 0;
        RunManager.Instance!.ActionQueueSynchronizer.RequestEnqueue(new EndPlayerTurnAction(player, turn));
        return new JsonObject { ["ended"] = true, ["turn"] = turn, ["ok"] = true };
    }

    private static Player? CurrentPlayer()
    {
        try
        {
            RunState? run = RunManager.Instance?.DebugOnlyGetState();
            return run != null && run.Players.Count > 0 ? run.Players[0] : null;
        }
        catch
        {
            return null;
        }
    }
}

/// <summary>Main-thread drain; attached to the scene tree root so it ticks every frame.</summary>
public partial class SimNode : Node
{
    private int _frames;
    private SimHudOverlay? _hud;

    public override void _Ready()
    {
        ProcessMode = ProcessModeEnum.Always;
        SetProcessUnhandledKeyInput(!SimArenaLayout.Requested);
        if (SimArenaLayout.Requested) AddChild(new SimArenaLayout { Name = "ArenaInput" });
        SetProcess(true);
        SetProcessInternal(true);
        Log.Info("[ninefold] pump ready in tree=" + IsInsideTree(), 0);
    }

    private static bool _firstFrameDone;

    public override void _Process(double delta)
    {
        if (!_firstFrameDone)
        {
            _firstFrameDone = true;
            SimEntry.DisableFtue();
        }

        if (++_frames == 1)
        {
            Log.Info("[ninefold] pump is running", 0);
        }

        if (SimEntry.QuitRequested && SimArenaLayout.Instance is { } closingArena)
        {
            _hud?.Release();
            _hud = null;
            SimRpc.Pump();
            closingArena.UpdateShutdown();
            return;
        }
        SimRpc.Pump();
        if (DisplayServer.GetName() == "headless") return;
        try
        {
            if (_hud == null && (SimArenaLayout.Instance != null || SimHost.RunId != null))
            {
                _hud = new SimHudOverlay();
                AddChild(_hud);
                _hud.Build(SimArenaLayout.Instance);
            }
            _hud?.TrackSession(SimArenaLayout.Instance?.InLobby == true ? null : SimHost.RunId);
            _hud?.Update();
        }
        catch (Exception error)
        {
            Log.Warn("[ninefold] HUD update failed: " + error.Message, 0);
            _hud?.HideContent();
        }
    }

    public override void _ExitTree() => SimRpc.Stop();

    public override void _Input(InputEvent @event)
    {
        if (@event is not InputEventMouse || _hud == null) return;
        if (@event is InputEventMouseMotion { Relative: var delta } && delta != Vector2.Zero)
            _hud.NotifyMouseMotion();
        try { _hud.UpdateHitTesting(); }
        catch (Exception error) { Log.Warn("[ninefold] HUD input update failed: " + error.Message, 0); }
    }

    public override void _UnhandledKeyInput(InputEvent @event)
    {
        if (@event is not InputEventKey { Pressed: true, Echo: false } key
            || GetViewport().GuiGetFocusOwner() is LineEdit or TextEdit)
            return;
        if (SimHudOverlay.HotkeyMatches(key) && _hud?.Toggle() == true || SimHost.HandleReturnKey(key))
            GetViewport().SetInputAsHandled();
    }

}
