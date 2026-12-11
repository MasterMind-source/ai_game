using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.CompilerServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using MegaCrit.Sts2.Core.Combat;
using MegaCrit.Sts2.Core.Entities.Cards;
using MegaCrit.Sts2.Core.Entities.Creatures;
using MegaCrit.Sts2.Core.Entities.Multiplayer;
using MegaCrit.Sts2.Core.Entities.Players;
using MegaCrit.Sts2.Core.Entities.Potions;
using MegaCrit.Sts2.Core.Entities.Rngs;
using MegaCrit.Sts2.Core.GameActions;
using MegaCrit.Sts2.Core.Helpers;
using MegaCrit.Sts2.Core.Localization;
using MegaCrit.Sts2.Core.Models;
using MegaCrit.Sts2.Core.MonsterMoves.Intents;
using MegaCrit.Sts2.Core.Nodes.CommonUi;
using MegaCrit.Sts2.Core.Nodes.Potions;
using MegaCrit.Sts2.Core.Rooms;
using MegaCrit.Sts2.Core.Runs;

namespace Ninefold.Sim;

public static partial class SimState
{
    private sealed record CardIdentity(long Id);
    private static readonly ConditionalWeakTable<CardModel, CardIdentity> CardIdentities = new();
    private static long _nextCardId;
    private static readonly Regex IconTag = new(@"\[img(?:=[^\]]*)?\]([^\[]+)\[/img\]", RegexOptions.IgnoreCase);
    private static readonly Regex FormattingTag = new(
        @"\[/?(?:b|i|u|s|gold|blue|red|green|purple|pink|orange|yellow|gray|white|aqua|color|font|font_size|center|left|right|wave|shake|rainbow|pulse|fade|url|outline_size|outline_color)(?:[= ][^\]]*)?\]",
        RegexOptions.IgnoreCase);

    internal static void ResetCardTracking()
    {
        CardIdentities.Clear();
        _nextCardId = 0;
    }

    internal static string CardHandle(CardModel card) =>
        "card#" + CardIdentities.GetValue(card, _ => new CardIdentity(++_nextCardId)).Id + ":" + card.Id.Entry;

    internal static bool MatchesCardHandle(CardModel card, string? handle) =>
        CardIdentities.TryGetValue(card, out var identity) && handle == $"card#{identity.Id}:{card.Id.Entry}";

    internal static string Render(LocString? value)
    {
        try { return StripTags(value?.GetFormattedText() ?? ""); }
        catch (Exception) { return ""; }
    }

    internal static string DescribeCard(CardModel card, PileType pile, PileType? fallback = null)
    {
        try { return StripTags(card.GetDescriptionForPile(pile)); }
        catch (Exception)
        {
            return fallback is PileType other
                ? DescribeCard(card, other)
                : SafeDescription(() => Render(card.Description));
        }
    }

    private static string StripTags(string text)
    {
        return FormattingTag.Replace(IconTag.Replace(text, match =>
        {
            string image = match.Groups[1].Value;
            if (image.EndsWith("_energy_icon.png", StringComparison.OrdinalIgnoreCase)) return "[能量]";
            if (image.EndsWith("/star_icon.png", StringComparison.OrdinalIgnoreCase)) return "[星辉]";
            return "";
        }), "");
    }

    internal static JsonObject DetailedCard(CardModel card, PileType pile)
    {
        JsonObject result = CaptureCard(card);
        result["name"] = Render(card.TitleLocString);
        result["cardInstanceId"] = CardHandle(card);
        result["energyCost"] = card.EnergyCost.GetAmountToSpend();
        result["costsX"] = card.EnergyCost.CostsX;
        result["starCost"] = card.GetStarCostWithModifiers();
        result["renderedDesc"] = DescribeCard(card, pile);
        result["rarity"] = card.Rarity.ToString();
        if (card.Affliction != null) result["affliction"] = card.Affliction.Id.Entry;
        return result;
    }

    internal static JsonObject ObservePlayer(Player player, bool audit)
    {
        JsonObject result = CaptureCreature(player.Creature);
        result["character"] = player.Character.Id.Entry;
        result["gold"] = player.Gold;
        result["energy"] = player.PlayerCombatState?.Energy ?? 0;
        result["maxEnergy"] = player.MaxEnergy;
        result["relics"] = new JsonArray(player.Relics.Select(relic => (JsonNode)new JsonObject
        {
            ["id"] = relic.Id.Entry, ["name"] = Render(relic.Title), ["counter"] = relic.DisplayAmount, ["showCounter"] = relic.ShowCounter,
            ["status"] = relic.Status.ToString(), ["renderedDesc"] = SafeDescription(() => Render(relic.DynamicDescription)),
        }).ToArray());
        result["potions"] = new JsonArray(player.PotionSlots.Select((potion, slot) => (JsonNode)new JsonObject
        {
            ["slot"] = slot, ["id"] = potion?.Id.Entry, ["name"] = Render(potion?.Title), ["empty"] = potion == null,
            ["usage"] = potion?.Usage.ToString(), ["targetType"] = potion?.TargetType.ToString(),
            ["renderedDesc"] = potion == null ? "" : SafeDescription(() => Render(potion.DynamicDescription)),
        }).ToArray());
        result["maxPotionCount"] = player.MaxPotionCount;
        result["masterDeck"] = new JsonArray(player.Deck.Cards.Select(card =>
        {
            JsonObject entry = CaptureCard(card);
            entry["name"] = Render(card.TitleLocString);
            entry["energyCost"] = card.EnergyCost.GetAmountToSpend();
            entry["costsX"] = card.EnergyCost.CostsX;
            entry["starCost"] = card.GetStarCostWithModifiers();
            entry["renderedDesc"] = DescribeCard(card, PileType.Deck, PileType.None);
            entry["rarity"] = card.Rarity.ToString();
            return (JsonNode)entry;
        }).ToArray());
        result["stars"] = 0;
        result["orbs"] = new JsonArray();

        var combat = player.PlayerCombatState;
        result["hand"] = combat == null ? new JsonArray() :
            new JsonArray(combat.Hand.Cards.Select(card => (JsonNode)DetailedCard(card, PileType.Hand)).ToArray());
        result["discardPile"] = Pile(combat?.DiscardPile);
        result["exhaustPile"] = Pile(combat?.ExhaustPile);
        var cards = combat?.DrawPile.Cards ?? Array.Empty<CardModel>();
        JsonObject draw = new()
        {
            ["count"] = cards.Count,
            ["composition"] = new JsonArray(cards.Select(card => CaptureCard(card).ToJsonString())
                .GroupBy(card => card).OrderBy(group => group.Key, StringComparer.Ordinal).Select(group =>
                {
                    var data = (JsonObject)JsonNode.Parse(group.Key)!;
                    data["count"] = group.Count();
                    return (JsonNode)data;
                }).ToArray()),
        };
        if (audit) draw["ordered"] = Pile(combat?.DrawPile);
        result["drawPile"] = draw;
        if (combat != null) CaptureCombatResources(result, player, combat);
        return result;
    }

    private static JsonArray Pile(CardPile? pile) =>
        new(pile?.Cards.Select(card => (JsonNode)CaptureCard(card)).ToArray() ?? Array.Empty<JsonNode>());

    private static string SafeDescription(Func<string> render)
    {
        try { return render(); }
        catch (Exception) { return ""; }
    }

    internal static string CreatureHandle(Creature creature) => creature.IsPlayer ? "player" :
        (creature.Side == CombatSide.Enemy ? "enemy#" : "ally#") + creature.CombatId;

    internal static JsonArray ObserveEnemies(CombatState? combat)
    {
        JsonArray result = new();
        if (combat == null) return result;
        var targets = combat.HittableEnemies.ToList();
        foreach (Creature enemy in combat.Enemies)
        {
            JsonObject item = CaptureCreature(enemy);
            int index = targets.IndexOf(enemy);
            item["enemyInstanceId"] = CreatureHandle(enemy);
            item["monsterId"] = enemy.Monster?.Id.Entry;
            item["hittable"] = index >= 0;
            item["targetIndex"] = index >= 0 ? index : null;
            JsonArray intents = new();
            if (enemy.Monster?.NextMove is { } move)
            {
                item["intent"] = move.StateId;
                foreach (AbstractIntent intent in move.Intents)
                {
                    JsonObject details = new() { ["type"] = intent.GetType().Name };
                    if (intent is AttackIntent attack)
                    {
                        details["totalDamage"] = (double)attack.GetTotalDamage(combat.PlayerCreatures, enemy);
                        details["repeats"] = attack.Repeats;
                    }
                    intents.Add(details);
                }
            }
            item["intents"] = intents;
            result.Add(item);
        }
        return result;
    }

    internal static Creature[] Allies(CombatState? combat) =>
        combat?.Allies.Where(ally => ally.IsAlive && !ally.IsPlayer).ToArray() ?? Array.Empty<Creature>();

    internal static JsonArray ObserveAllies(CombatState? combat) => new(Allies(combat).Select((ally, index) =>
    {
        JsonObject item = CaptureCreature(ally);
        item["allyInstanceId"] = CreatureHandle(ally);
        item["targetIndex"] = index;
        return (JsonNode)item;
    }).ToArray());
}

internal static partial class SimProtocol
{
    private static bool NativeRefreshPending =>
        CombatManager.Instance.StateTracker._combatStateChangedDeferredTask is { IsCompleted: false }
        || SimFlows.RelicDisplayPending;

    private static bool EngineBusy()
    {
        if (RunManager.Instance.DebugOnlyGetState() == null) return false;
        var manager = RunManager.Instance;
        // Native card/enchantment recalculation runs on the next process frame,
        // after the action executor has already drained. Include that task so
        // neither the audit snapshot nor SpireNet sees the preceding values.
        return SimFlows.Transitioning || CombatManager.Instance.IsStarting || CombatManager.Instance.IsEnding
            || NativeRefreshPending
            || manager.ActionExecutor is { } executor && (executor.IsRunning || executor.CurrentlyRunningAction != null)
            || !manager.ActionQueueSet.IsEmpty;
    }

    private static Snapshot ReadSnapshot(bool includeAudit, bool captureSpire)
    {
        RunState? live = SimHost.LiveRun();
        RunState? run = live ?? (SimHost.Phase == "ended" ? SimHost.Run : null);
        bool inRun = live != null;
        bool ended = SimHost.Phase == "ended";
        var player = run?.Players.FirstOrDefault();
        PlayerCombatState? playerCombat = player?.PlayerCombatState;
        var combat = CombatManager.Instance;
        bool inCombat = inRun && combat.IsInProgress;
        bool busy = inRun && EngineBusy();
        CombatState? state = inCombat ? combat.DebugOnlyGetState() : null;
        string awaiting = ended ? "gameover" : inRun ? SimFlows.Awaiting(protocol: true) :
            SimHost.Phase is "booting" or "starting" ? "booting" : "none";
        bool blocked = NModalContainer.Instance?.OpenModal != null || NativeRefreshPending;
        bool selection = awaiting is "select" or "card";
        if (!selection && SimFlows.NativeSelectionPending) blocked = true;
        Selection? scope = awaiting == "select" ? SimFlows.CaptureSelection() : null;
        bool readyToEndTurn = inCombat && player != null && combat.IsPlayerReadyToEndTurn(player);
        bool canAct = inCombat && state?.CurrentSide == CombatSide.Player && player?.Creature.IsAlive == true
            && !readyToEndTurn && !busy && !blocked && !combat.PlayerActionsDisabled
            && awaiting == "none" && RunManager.Instance.ActionQueueSynchronizer.CombatState == ActionSynchronizerCombatState.PlayPhase;
        bool canEndTurn = canAct && playerCombat != null;
        bool idle = inRun && SimHost.AiOwnsWrites && _active == null && !blocked && !SimFlows.Transitioning
            && (selection || (!busy && awaiting is not ("moving" or "booting" or "gameover")));

        List<LegalAction> actions = new();
        object? spireContext = captureSpire && canAct && state != null ? state : null;
        if (inRun && SimHost.AiOwnsWrites && !blocked && !SimFlows.Transitioning && (selection || !busy))
        {
            if (canAct && playerCombat != null)
                AddCombatActions(actions, player!, playerCombat, state!, canEndTurn);
            if (awaiting != "select") SimFlows.AddRoomActions(awaiting, actions, run!, captureSpire, ref spireContext);
            if (!selection && player != null && actions.Count > 0) AddPotionActions(actions, player, state, canAct);
        }
        bool ready = idle && (scope != null || actions.Count != 0);
        if (!ready) actions.Clear();
        if (!SimHost.AiOwnsWrites) scope = null;

        JsonObject? config = run == null ? null : new JsonObject
        {
            ["rawSeed"] = SimHost.RawSeed, ["stringSeed"] = run.Rng.StringSeed, ["numericSeed"] = run.Rng.Seed,
            ["character"] = player?.Character.Id.Entry, ["acts"] = Strings(run.Acts.Select(act => act.Id.Entry)),
            ["ascension"] = run.AscensionLevel, ["startRoomMode"] = SimBootstrapSettings.Current.RoomType.ToString(),
            ["fastMode"] = SimHost.FastMode,
        };
        JsonObject data = new()
        {
            ["ok"] = true, ["hostPhase"] = SimHost.Phase, ["runId"] = SimHost.RunId,
            ["awaiting"] = awaiting, ["effectiveConfig"] = config,
            ["combat"] = inCombat ? new JsonObject
            {
                ["inCombat"] = true, ["turn"] = playerCombat?.TurnNumber,
                ["side"] = state?.CurrentSide.ToString(), ["canAct"] = canAct, ["canEndTurn"] = canEndTurn,
                ["readyToEndTurn"] = readyToEndTurn, ["busy"] = busy,
                ["playerActionsDisabled"] = combat.PlayerActionsDisabled,
            } : null,
            ["player"] = inRun && player != null ? SimState.ObservePlayer(player, audit: true) : null,
            ["enemies"] = SimState.ObserveEnemies(state), ["allies"] = SimState.ObserveAllies(state),
            ["terminal"] = SimHost.Terminal?.DeepClone(),
        };
        if (SimHost.StartError is string startError) data["startError"] = startError;
        if (SimHost.RunLoss != null) data["runLoss"] = SimHost.RunLoss.DeepClone();
        if (run != null)
        {
            data["actIndex"] = run.CurrentActIndex;
            data["totalFloor"] = run.TotalFloor;
            data["room"] = run.CurrentRoom?.Id.ToString();
            data["roomType"] = run.CurrentRoom?.RoomType.ToString();
            data["encounterId"] = (run.CurrentRoom as CombatRoom)?.Encounter.Id.Entry;
            data["mapCoord"] = run.CurrentMapCoord is { } coord ? new JsonArray(coord.col, coord.row) : null;
        }
        if (inRun && awaiting == "map" && run?.Map != null)
        {
            try { data["map"] = SimFlows.ObserveMap(run); }
            catch (Exception) { }
        }
        if (inRun && awaiting == "event" && SimFlows.ObserveEvent() is { } eventData)
            data["event"] = eventData;

        JsonArray rng = run == null ? new JsonArray() : CaptureRng(run);
        JsonObject canonical = (JsonObject)data.DeepClone();
        canonical.Remove("runId");
        canonical.Remove("startError");
        // The same rule state produces the same digest across rendering modes and launch identities.
        canonical["actions"] = ActionsJson(actions);
        canonical["scope"] = scope?.Candidates.DeepClone();
        canonical["scopeRules"] = scope == null ? null : new JsonArray(scope.Screen, scope.Min, scope.Max, scope.Ordered, scope.Cancelable);
        canonical["rng"] = rng.DeepClone();
        canonical["schema"] = 1;
        RemovePresentation(canonical);
        string fingerprint = Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(canonical.ToJsonString()))).ToLowerInvariant();
        if (includeAudit)
            data["audit"] = new JsonObject { ["rng"] = rng, ["canonicalDigest"] = fingerprint, ["schema"] = 1 };
        else if (data["player"]?["drawPile"] is JsonObject draw)
            draw.Remove("ordered");

        data["bossesDefeated"] = SimHost.DefeatedBosses;
        return new(data, actions, scope, ready, fingerprint, spireContext);
    }

    private static void RemovePresentation(JsonNode? node)
    {
        if (node is JsonObject obj)
        {
            foreach (string key in new[] { "renderedDesc", "name", "title", "description" }) obj.Remove(key);
            foreach (var (_, value) in obj) RemovePresentation(value);
        }
        else if (node is JsonArray array)
        {
            foreach (JsonNode? child in array) RemovePresentation(child);
        }
    }

    private static JsonArray CaptureRng(RunState run)
    {
        JsonArray result = new();
        void Add(string group, ulong seed, Enum stream, int counter) =>
            result.Add(new JsonObject
            {
                ["name"] = group + "." + stream,
                ["seed"] = unchecked(seed + StringHelper.GetDeterministicHashCode(StringHelper.SnakeCase(stream.ToString()))),
                ["counter"] = counter,
            });

        foreach (RunRngType type in Enum.GetValues<RunRngType>())
            Add("run", run.Rng.Seed, type, run.Rng.GetRng(type).ToSerializable().counter);
        for (int i = 0; i < run.Players.Count; i++)
        {
            var rng = run.Players[i].PlayerRng;
            foreach (PlayerRngType type in Enum.GetValues<PlayerRngType>())
                Add("player" + i, rng.Seed, type, rng.GetRng(type).ToSerializable().counter);
        }
        return result;
    }

    private static void AddCombatActions(List<LegalAction> actions, Player player, PlayerCombatState combat, CombatState state, bool canEndTurn)
    {
        for (int i = 0; i < combat.Hand.Cards.Count; i++)
        {
            CardModel card = combat.Hand.Cards[i];
            if (!card.CanPlay()) continue;
            foreach (Creature? target in Targets(card.TargetType, state, player, potion: false))
            {
                if (!card.CanPlayTargeting(target)) continue;
                string? targetHandle = target == null ? null : SimState.CreatureHandle(target);
                string cardHandle = SimState.CardHandle(card);
                actions.Add(new("play_card", "play_card:" + cardHandle + (targetHandle == null ? "" : "->" + targetHandle),
                    new JsonObject
                    {
                        ["cardInstanceId"] = cardHandle, ["cardId"] = card.Id.Entry, ["handIndex"] = i,
                        ["targetType"] = card.TargetType.ToString(), ["targetHandle"] = targetHandle,
                        ["energyCost"] = card.EnergyCost.GetAmountToSpend(), ["costsX"] = card.EnergyCost.CostsX,
                        ["starCost"] = card.GetStarCostWithModifiers(),
                    }, () => card.TryManualPlay(target) ? Done() : SimHost.Error("ERR_INVALID_ACTION", "Card became unplayable"), card, i, target));
            }
        }

        if (canEndTurn)
        {
            int turn = combat.TurnNumber;
            actions.Add(new("end_turn", "end_turn:" + turn, new JsonObject { ["turn"] = turn }, () =>
            {
                RunManager.Instance.ActionQueueSynchronizer.RequestEnqueue(new EndPlayerTurnAction(player, turn));
                return Done();
            }));
        }
    }

    private static IEnumerable<Creature?> Targets(TargetType type, CombatState? combat, Player player, bool potion) => type switch
    {
        TargetType.AnyEnemy => (IEnumerable<Creature?>?)combat?.HittableEnemies ?? Array.Empty<Creature>(),
        TargetType.AnyAlly => SimState.Allies(combat),
        TargetType.AnyPlayer => combat?.PlayerCreatures ?? new[] { player.Creature },
        TargetType.Self when potion => new[] { player.Creature },
        _ => new Creature?[] { null },
    };

    private static void AddPotionActions(List<LegalAction> actions, Player player, CombatState? combat, bool canUseInCombat)
    {
        if (!player.CanUseOrRemovePotions || RunManager.Instance.IsPotionUseLocked) return;
        for (int i = 0; i < player.PotionSlots.Count; i++)
        {
            if (player.PotionSlots[i] is not { IsQueued: false } potion) continue;
            int slot = i;
            string id = potion.Id.Entry;
            if (potion.Usage is PotionUsage.AnyTime or PotionUsage.CombatOnly
                && NPotionPopup.CanEnableUseButton(potion.Usage, canUseInCombat, potion.PassesCustomUsabilityCheck))
            {
                foreach (Creature? target in Targets(potion.TargetType, combat, player, potion: true))
                {
                    if (!potion.IsValidTarget(target)) continue;
                    string? targetHandle = target == null ? null : SimState.CreatureHandle(target);
                    actions.Add(new("use_potion", $"use_potion:{slot}:{id}" + (targetHandle == null ? "" : "->" + targetHandle),
                        new JsonObject { ["slot"] = slot, ["potionId"] = id, ["targetHandle"] = targetHandle }, () =>
                        {
                            potion.EnqueueManualUse(target);
                            return Done();
                        }, potion, slot, target));
                }
            }
            actions.Add(new("drop_potion", $"drop_potion:{slot}:{id}", new JsonObject { ["slot"] = slot, ["potionId"] = id }, () =>
            {
                RunManager.Instance.ActionQueueSynchronizer.RequestEnqueue(new DiscardPotionGameAction(player, (uint)slot, combat != null));
                return Done();
            }, potion, slot));
        }
    }
}
