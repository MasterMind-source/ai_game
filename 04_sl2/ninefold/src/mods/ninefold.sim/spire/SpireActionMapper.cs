using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.Json.Nodes;
using MegaCrit.Sts2.Core.Combat;
using MegaCrit.Sts2.Core.Entities.CardRewardAlternatives;
using MegaCrit.Sts2.Core.Entities.Cards;
using MegaCrit.Sts2.Core.Entities.Creatures;
using MegaCrit.Sts2.Core.Entities.Merchant;
using MegaCrit.Sts2.Core.Entities.RestSite;
using MegaCrit.Sts2.Core.Events;
using MegaCrit.Sts2.Core.Map;
using MegaCrit.Sts2.Core.Models;
using MegaCrit.Sts2.Core.Rewards;
using SpireHost.Driver;

namespace Ninefold.Sim.Spire;

internal static class SpireActionMapper
{
    private sealed record Submission(int ActionId, string Handle, JsonObject? Selection = null, string? Reason = null,
        int[]? CandidateIndices = null);

    internal static Decision Build(string window, object? context, IReadOnlyList<SimProtocol.LegalAction> actions,
        SimProtocol.Selection? scope, string selectionId, bool fullSelection = false)
    {
        var run = SpireBridge.Context!.Run;
        var player = run.Players.Single();
        if (scope != null) return Selection(scope, selectionId, player, fullSelection);

        DecisionKind kind = window switch
        {
            "none" when context is CombatState => DecisionKind.Combat,
            "map" or "act" => DecisionKind.Map,
            "reward" when context is TreasureContext => DecisionKind.Treasure,
            "reward" => DecisionKind.Reward,
            "card" => DecisionKind.CardReward,
            "event" => DecisionKind.Event,
            "shop" => DecisionKind.Shop,
            "rest" => DecisionKind.Rest,
            "treasure" => DecisionKind.Treasure,
            _ => throw new InvalidOperationException($"Unsupported Spire decision window: {window}"),
        };
        IReadOnlyList<Creature> creatures = context is CombatState combat ? combat.Creatures : Array.Empty<Creature>();
        if (context is CombatState)
        {
            CombatContext combatContext = new() { State = (CombatState)context, AllyCount = ((CombatState)context).Allies.Count };
            combatContext.Creatures.AddRange(creatures);
            var seat = combatContext.SeatSlot(0, player);
            seat.State = NotReady.Ready;
            for (int slot = 0; slot < player.PlayerCombatState!.Hand.Cards.Count; slot++)
            {
                bool playable = actions.Any(action => action.Kind == "play_card" && action.Slot == slot);
                seat.HandPlayable.Add(playable);
                seat.HandReason.Add(default);
                seat.HandPreventer.Add(null);
            }
            context = combatContext;
        }
        else if (kind == DecisionKind.Map)
        {
            MapContext map = new() { Map = run.Map };
            map.Travelable.AddRange(actions.Where(action => action.Kind == "map_go").Select(action => (MapPoint)action.Model!));
            context = map;
        }
        else if (context is EventModel ev)
        {
            EventContext page = new();
            page.BeginPage(ev);
            if (ev.IsFinished) page.AddSynthesizedProceed();
            else
                for (int i = 0; i < ev.CurrentOptions.Count; i++)
                {
                    EventOption option = ev.CurrentOptions[i];
                    bool legal = actions.Any(action => ReferenceEquals(action.Model, option));
                    page.AddOption(option, i, !option.IsLocked && option.WillKillPlayer?.Invoke(player) == true).Legal = legal;
                }
            context = page;
        }

        int subKind = kind == DecisionKind.Treasure
            ? (int)(window == "treasure" ? TreasurePhase.Chest : TreasurePhase.Relic) : 0;
        Decision decision = new(kind, null, subKind: subKind, context: context);
        for (int i = 0; i < actions.Count; i++)
        {
            var action = actions[i];
            int slot = action.Slot;
            (Verb verb, GameRef source) = action.Kind switch
            {
                "play_card" => (Verb.PlayCard, GameRef.OfCard((CardModel)action.Model!, slot)),
                "end_turn" => (Verb.EndTurn, GameRef.None),
                "use_potion" => (Verb.UsePotion, GameRef.OfPotionSlot(player, slot)),
                "drop_potion" => (Verb.DiscardPotion, GameRef.OfPotionSlot(player, slot)),
                "map_go" => (Verb.Travel, GameRef.OfMapPoint((MapPoint)action.Model!)),
                "reward_take" when action.Model is RelicModel relic => (Verb.ChooseOption, GameRef.OfTreasureRelic(relic, slot)),
                "reward_take" => (Verb.ChooseOption, GameRef.OfReward((Reward)action.Model!, slot)),
                "card_take" => (Verb.PickOfferCard, GameRef.OfCard((CardModel)action.Model!, slot)),
                "card_alternative" => (Verb.ChooseOption, GameRef.OfCardRewardAlt((CardRewardAlternative)action.Model!, slot)),
                "shop_buy" => (Verb.ChooseOption, GameRef.OfShopEntry((MerchantEntry)action.Model!, slot)),
                "event_choose" when action.Model is EventOption option => (Verb.ChooseOption, GameRef.OfEventOption(option, slot)),
                "rest_choose" => (Verb.ChooseOption, GameRef.OfRestOption((RestSiteOption)action.Model!, slot)),
                "treasure_open" => (Verb.OpenChest, GameRef.None),
                "reward_skip" when context is TreasureContext => (Verb.Skip, GameRef.None),
                "reward_skip" or "shop_leave" or "event_choose" or "act_proceed" => (Verb.Proceed, GameRef.None),
                _ => throw new InvalidOperationException($"Unsupported Spire action family: {action.Kind}"),
            };
            GameRef target = GameRef.None;
            if (action.Target != null)
            {
                if (creatures.Count == 0 && action.Kind == "use_potion" && ReferenceEquals(action.Target, player.Creature))
                {
                    // Outside combat the owner is implicit in the potion row's seat.
                }
                else
                {
                    int ordinal = creatures.ToList().IndexOf(action.Target);
                    if (ordinal < 0) throw new InvalidOperationException($"Target outside Spire creature table: {action.Handle}");
                    // Protocol 0.4 includes friendly summons for AnyAlly. Their live creature rows are representable.
                    target = GameRef.OfCreature(action.Target, ordinal);
                }
            }
            decision.Add(verb, 0, source, target, payload: new Submission(i, action.Handle));
        }
        return decision;
    }

    private static Decision Selection(SimProtocol.Selection scope, string selectionId, MegaCrit.Sts2.Core.Entities.Players.Player player,
        bool fullSelection)
    {
        if (scope.Cards == null)
        {
            var bundles = SimFlows.PreviewBundles ?? throw new InvalidOperationException($"Unsupported selection: {scope.Screen}");
            Decision bundle = new(DecisionKind.Bundle, null, context: new BundleContext
            {
                Player = player, Bundles = bundles, CanSkip = scope.Cancelable,
            });
            for (int i = 0; i < bundles.Count; i++)
                bundle.Add(Verb.ChooseOption, 0, GameRef.OfBundle(bundles[i], i),
                    payload: SelectionSubmission(scope, selectionId, i));
            if (scope.Cancelable) bundle.Add(Verb.Skip, 0, payload: SelectionSubmission(scope, selectionId, -1));
            return bundle;
        }

        CardSelectKind kind = scope.Screen switch
        {
            "NPlayerHand" => CardSelectKind.Hand,
            "NChooseACardSelectionScreen" => CardSelectKind.ChooseACard,
            "NCombatPileCardSelectScreen" => CardSelectKind.CombatPile,
            "NDeckUpgradeSelectScreen" => CardSelectKind.DeckUpgrade,
            "NDeckTransformSelectScreen" => CardSelectKind.DeckTransform,
            "NDeckEnchantSelectScreen" => CardSelectKind.DeckEnchant,
            _ => CardSelectKind.SimpleGrid,
        };
        bool single = scope.RawMin == 1 && scope.RawMax == 1 && scope.Min == 1 && scope.Max == 1;
        CardSelectContext selection = new()
        {
            Kind = kind, Player = player, Options = scope.Cards, MinSelect = scope.Min, MaxSelect = scope.Max,
            RawMin = scope.RawMin, RawMax = scope.RawMax, Pile = scope.Pile, InstanceCount = scope.Cards.Count,
            Cancelable = scope.Cancelable, CanSkip = scope.Min == 0, InCombat = CombatManager.Instance.IsInProgress,
            PromptTable = scope.PromptKey?.LocTable ?? "", PromptKey = scope.PromptKey?.LocEntryKey ?? "",
        };
        Decision decision = new(DecisionKind.CardSelect, null, subKind: (int)kind, context: selection);
        string? reason = single || fullSelection ? null : $"complex_selection:{scope.Screen}:min={scope.RawMin}:max={scope.RawMax}:effectiveMin={scope.Min}:effectiveMax={scope.Max}";
        for (int i = 0; i < scope.Cards.Count; i++)
            decision.Add(Verb.SelectCard, 0, GameRef.OfCard(scope.Cards[i], i),
                payload: fullSelection
                    ? new Submission(i, scope.Candidates[i]!["handle"]!.GetValue<string>(), CandidateIndices: new[] { i })
                    : SelectionSubmission(scope, selectionId, i, reason));
        if (scope.Cancelable)
            decision.Add(Verb.Cancel, 0, payload: SelectionSubmission(scope, selectionId, -1, reason));
        if (scope.Min == 0 || fullSelection)
            decision.Add(Verb.ConfirmSelection, 0, payload: fullSelection
                ? new Submission(-1, selectionId, new JsonObject
                {
                    ["selectionId"] = selectionId, ["mode"] = "take", ["indices"] = new JsonArray(),
                })
                : new Submission(-1, selectionId, Reason: reason));
        return decision;
    }

    private static Submission SelectionSubmission(SimProtocol.Selection scope, string selectionId, int index, string? reason = null)
    {
        string handle = index < 0 ? selectionId + ":cancel" : scope.Candidates[index]!["handle"]!.GetValue<string>();
        return new(index, handle, new JsonObject
        {
            ["selectionId"] = selectionId, ["mode"] = index < 0 ? "cancel" : "take",
            ["indices"] = index < 0 ? new JsonArray() : new JsonArray(index),
        }, reason);
    }

    internal static void Map(Decision decision, JsonObject frame)
    {
        JsonArray mapped = new();
        JsonArray unmapped = new();
        for (int row = 0; row < decision.Actions.Count; row++)
        {
            var submission = (Submission)decision.Actions[row].Payload!;
            JsonObject entry = new() { ["modelRow"] = row, ["handle"] = submission.Handle };
            if (submission.Reason != null)
            {
                entry["reason"] = submission.Reason;
                unmapped.Add(entry);
            }
            else
            {
                entry["actionId"] = submission.ActionId;
                if (submission.Selection != null) entry["selection"] = submission.Selection;
                if (submission.CandidateIndices != null)
                    entry["candidateIndices"] = new JsonArray(submission.CandidateIndices.Select(i => (JsonNode?)JsonValue.Create(i)).ToArray());
                mapped.Add(entry);
            }
        }
        frame["actionMap"] = mapped;
        frame["unmappedCount"] = unmapped.Count;
        if (unmapped.Count > 0) frame["unmapped"] = unmapped;
    }
}
