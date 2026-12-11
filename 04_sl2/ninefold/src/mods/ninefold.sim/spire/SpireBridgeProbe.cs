using System;
using System.Linq;
using System.Text.Json.Nodes;
using System.Threading.Tasks;
using HarmonyLib;
using MegaCrit.Sts2.Core.CardSelection;
using MegaCrit.Sts2.Core.Commands;
using MegaCrit.Sts2.Core.Entities.Cards;
using MegaCrit.Sts2.Core.GameActions.Multiplayer;
using MegaCrit.Sts2.Core.Localization;
using MegaCrit.Sts2.Core.Models;
using MegaCrit.Sts2.Core.Models.Relics;
using SpireHost.Driver;

namespace Ninefold.Sim.Spire;

// Accessible only through the existing non-strict, headless determinism-probe gate.
internal static class SpireBridgeProbe
{
    private static Task? _pandora;
    private static TaskCompletionSource? _eventContinuation;

    internal static JsonObject EventBoundary(bool release)
    {
        if (release)
        {
            _eventContinuation!.SetResult();
            return SimProtocol.Done();
        }
        if (SimHost.LiveRun()!.CurrentRoom is not MegaCrit.Sts2.Core.Rooms.EventRoom room)
            throw new InvalidOperationException("Event probe requires an event room");
        var original = room.LocalMutableEvent!;
        var model = ModelDb.Event<MegaCrit.Sts2.Core.Models.Events.SlipperyBridge>().ToMutable();
        model.Owner = original.Owner;
        var events = MegaCrit.Sts2.Core.Runs.RunManager.Instance.EventSynchronizer._events;
        events[events.IndexOf(original)] = model;
        var key = "SLIPPERY_BRIDGE.pages.INITIAL.options.HOLD_ON_0";
        var description = model.InitialDescription;
        var continuation = new TaskCompletionSource();
        _eventContinuation = continuation;
        async Task Choose()
        {
            await continuation.Task;
            model.SetEventState(description, new[]
            {
                new MegaCrit.Sts2.Core.Events.EventOption(model, () => Task.CompletedTask, key),
                new MegaCrit.Sts2.Core.Events.EventOption(model, () => Task.CompletedTask, key),
            });
        }
        model.SetEventState(description, new[]
        {
            new MegaCrit.Sts2.Core.Events.EventOption(model, Choose, key),
        });
        return SimProtocol.Done();
    }

    internal static JsonObject RelicBoundary()
    {
        var relic = (IronClub)ModelDb.Relic<IronClub>().ToMutable();
        relic.Owner = SimHost.LiveRun()!.Players.Single();
        relic.CardsPlayed = 5;
        var activation = AccessTools.DeclaredMethod(typeof(IronClub), "DoActivateVisuals");
        activation.Invoke(relic, null);
        var observation = SimProtocol.Observe(true, true);
        observation["probeDisplayAmount"] = relic.DisplayAmount;
        return observation;
    }

    internal static JsonObject RefreshBoundary()
    {
        var tracker = MegaCrit.Sts2.Core.Combat.CombatManager.Instance.StateTracker;
        tracker.NotifyCombatStateChanged("SpireBoundaryProbe");
        return SimProtocol.Observe(true, true);
    }

    internal static JsonObject Status()
    {
        if (_pandora is { IsCompleted: true }) _pandora.GetAwaiter().GetResult();
        var patches = Harmony.GetAllPatchedMethods()
            .Where(method => Harmony.GetPatchInfo(method)?.Owners.Contains("ninefold.sim.spire.draw") == true)
            .Select(method => method.DeclaringType!.FullName + "." + method.Name).Order().ToArray();
        return new JsonObject
        {
            ["ok"] = true, ["enabled"] = SpireBridge.Enabled,
            ["patchCount"] = DrawKnowledgeTracker.PatchCount,
            ["patches"] = new JsonArray(patches.Select(name => (JsonNode)JsonValue.Create(name)!).ToArray()),
            ["hasContext"] = SpireBridge.Context != null,
            ["pandoraDone"] = _pandora?.IsCompletedSuccessfully,
        };
    }

    internal static JsonObject UnknownDraw()
    {
        var player = SpireBridge.Context!.Run.Players.Single();
        var pile = player.PlayerCombatState!.DrawPile;
        var knowledge = SpireBridge.Context.DrawKnowledge.GetOrCreate(player);
        if (knowledge.HasAnyConstraint || pile.Cards.Count < 2)
            throw new InvalidOperationException("Probe requires at least two unknown draw cards");
        var cards = pile._cards;
        var original = cards.ToArray();
        JsonObject before = SimProtocol.Observe(true, true);
        try
        {
            cards.Reverse(); // Deliberate hidden-state permutation, without a public shuffle event.
            JsonObject after = SimProtocol.Observe(true, true);
            return new JsonObject
            {
                ["ok"] = true, ["count"] = cards.Count,
                ["before"] = before["spireFrame"]!.DeepClone(),
                ["after"] = after["spireFrame"]!.DeepClone(),
                ["rngBefore"] = before["audit"]!["rng"]!.DeepClone(),
                ["rngAfter"] = after["audit"]!["rng"]!.DeepClone(),
            };
        }
        finally
        {
            cards.Clear();
            cards.AddRange(original);
            SimProtocol.Observe(true);
        }
    }

    internal static JsonObject Pandora()
    {
        if (_pandora is { IsCompleted: false }) throw new InvalidOperationException("Pandora probe is still running");
        _pandora = RelicCmd.Obtain<PandorasBox>(SimHost.LiveRun()!.Players.Single());
        return SimProtocol.Done();
    }

    internal static JsonObject Selection(string? scenario)
    {
        var player = SimHost.LiveRun()!.Players.Single();
        if (scenario == "bundle")
        {
            var bundles = player.Deck.Cards.Take(4).Chunk(2).Cast<System.Collections.Generic.IReadOnlyList<CardModel>>().ToArray();
            SimProtocol.Track(CardSelectCmd.FromChooseABundleScreen(player, bundles, canSkip: true));
            return SimProtocol.Done();
        }

        var prompt = new LocString("gameplay_ui", "CHOOSE_CARD_HEADER");
        var cards = scenario == "short" ? player.Deck.Cards.Take(1).ToArray() : player.Deck.Cards;
        var prefs = scenario switch
        {
            "short" => new CardSelectorPrefs(prompt, 3) { RequireManualConfirmation = true },
            "optional" => new CardSelectorPrefs(prompt, 0, 2) { Cancelable = true },
            _ => new CardSelectorPrefs(prompt, 2),
        };
        SimProtocol.Track(CardSelectCmd.FromSimpleGrid(new BlockingPlayerChoiceContext(), cards, player, prefs));
        return SimProtocol.Done();
    }

    internal static JsonObject EmptySingle()
    {
        var scope = new SimProtocol.Selection(new object(), "empty-single-probe", "", 0, 0, false, false,
            new JsonArray(), Array.Empty<MegaCrit.Sts2.Core.Models.CardModel>(), 1, 1);
        Decision decision = SpireActionMapper.Build("select", null, Array.Empty<SimProtocol.LegalAction>(), scope, "probe-empty");
        var frame = SpireBridge.Encode(decision, 0, null);
        frame["ok"] = true;
        return frame;
    }
}
