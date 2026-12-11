using System;
using SpireHost.Driver;
using System.Collections.Generic;
using System.Linq;
using System.Text.Json.Nodes;
using System.Threading.Tasks;
using HarmonyLib;
using MegaCrit.Sts2.Core.Entities.CardRewardAlternatives;
using MegaCrit.Sts2.Core.Entities.Cards;
using MegaCrit.Sts2.Core.Entities.Merchant;
using MegaCrit.Sts2.Core.Events;
using MegaCrit.Sts2.Core.Localization;
using MegaCrit.Sts2.Core.Map;
using MegaCrit.Sts2.Core.Models;
using MegaCrit.Sts2.Core.Nodes.Combat;
using MegaCrit.Sts2.Core.Nodes.Rooms;
using MegaCrit.Sts2.Core.Nodes.Screens;
using MegaCrit.Sts2.Core.Nodes.Screens.CardSelection;
using MegaCrit.Sts2.Core.Nodes.Screens.Overlays;
using MegaCrit.Sts2.Core.Rewards;
using MegaCrit.Sts2.Core.Rooms;
using MegaCrit.Sts2.Core.Runs;

namespace Ninefold.Sim;

public static partial class SimFlows
{
    private static bool ScreenAvailable(Godot.Node? screen) => screen is Godot.Control control
        && Godot.GodotObject.IsInstanceValid(control) && control.IsInsideTree() && control.IsVisibleInTree()
        && ReferenceEquals(NOverlayStack.Instance?.Peek(), screen);

    private static Task? CardChoiceTask => _cardScreen != null && Godot.GodotObject.IsInstanceValid(_cardScreen)
        && _cardSource?.GetValue(_cardScreen) is TaskCompletionSource<int?> source ? source.Task : null;

    private static bool CardChoicePending => ScreenAvailable(_cardScreen) && CardChoiceTask is { IsCompleted: false };

    private static bool IsPendingSelection(Godot.Node? screen, System.Reflection.FieldInfo? field)
    {
        if (screen == null || !Godot.GodotObject.IsInstanceValid(screen) || !screen.IsInsideTree()) return false;
        object? source = field?.GetValue(screen);
        return source?.GetType().GetProperty("Task")?.GetValue(source) is Task { IsCompleted: false };
    }

    internal static bool NativeSelectionPending => NCombatRoom.Instance?.Ui?.Hand?.IsInCardSelection == true
        || CardChoiceTask is { IsCompleted: false } || IsPendingSelection(_genericScreen, _genericSource);

    private static object? SelectionToken
    {
        get
        {
            if (NCombatRoom.Instance?.Ui?.Hand is { IsInCardSelection: true } hand)
            {
                var source = AccessTools.Field(typeof(NPlayerHand), "_selectionCompletionSource")?.GetValue(hand)
                    ?? AccessTools.Field(typeof(NPlayerHand), "_completionSource")?.GetValue(hand);
                return source ?? hand;
            }
            return ScreenAvailable(_genericScreen) && IsPendingSelection(_genericScreen, _genericSource)
                ? _genericSource!.GetValue(_genericScreen) : null;
        }
    }

    internal static object? DecisionSelectionToken => SelectionToken
        ?? (CardChoiceTask is { IsCompleted: false } ? CardChoiceTask : null)
        ?? (IsPendingSelection(_genericScreen, _genericSource) ? _genericSource?.GetValue(_genericScreen) : null);

    internal static Godot.Node? PreviewSelectionScreen =>
        NCombatRoom.Instance?.Ui?.Hand is { IsInCardSelection: true } hand ? hand : _genericScreen;

    internal static IReadOnlyList<CardModel> PreviewSelectionCards =>
        PreviewSelectionScreen is NPlayerHand hand ? HandSelectionCandidates(hand) : SelectCandidates();

    internal static IReadOnlyList<IReadOnlyList<CardModel>>? PreviewBundles =>
        _genericScreen is NChooseABundleSelectionScreen bundle
            ? _genericCards?.GetValue(bundle) as IReadOnlyList<IReadOnlyList<CardModel>> : null;

    internal static IReadOnlyList<Reward>? PreviewRewards => _rewardSet?.Rewards;
    internal static IReadOnlyList<RelicModel>? PreviewTreasureOffers => TreasureOffers;

    internal static SimProtocol.Selection? CaptureSelection()
    {
        if (SelectionToken is not { } token) return null;
        if (NCombatRoom.Instance?.Ui?.Hand is { IsInCardSelection: true } hand)
        {
            var prefs = (MegaCrit.Sts2.Core.CardSelection.CardSelectorPrefs)(AccessTools.Field(typeof(NPlayerHand), "_prefs")!.GetValue(hand)!);
            return FromCards(token, nameof(NPlayerHand), prefs.Prompt, prefs.MinSelect, prefs.MaxSelect, prefs.Cancelable,
                HandSelectionCandidates(hand), PileType.Hand);
        }
        if (_genericScreen is NChooseABundleSelectionScreen bundle)
        {
            var cards = (IEnumerable<IEnumerable<CardModel>>)_genericCards!.GetValue(bundle)!;
            var candidates = new JsonArray();
            foreach (var group in cards)
            {
                CardModel[] members = group.ToArray();
                int index = candidates.Count;
                candidates.Add(new JsonObject
                {
                    ["index"] = index, ["id"] = string.Join("+", members.Select(card => card.Id.Entry)),
                    ["handle"] = $"bundle#{index}:" + string.Join("+", members.Select(card => card.Id.Entry)),
                    ["renderedDesc"] = string.Join("\n", members.Select(card => SimState.DescribeCard(card, PileType.None))),
                    ["cards"] = new JsonArray(members.Select(card => (JsonNode)SimState.DetailedCard(card, PileType.None)).ToArray()),
                });
            }
            return new(token, nameof(NChooseABundleSelectionScreen), SimState.Render(new LocString("gameplay_ui", "CHOOSE_A_PACK")),
                1, 1, false, CanSkip(bundle), candidates);
        }
        if (_genericScreen is NChooseACardSelectionScreen choose)
            return FromCards(token, nameof(NChooseACardSelectionScreen), new LocString("gameplay_ui", "CHOOSE_CARD_HEADER"),
                1, 1, CanSkip(choose), SelectCandidates(), PileType.None);

        if (_genericScreen == null || GenericPrefs() is not { } options) return null;
        PileType pile = _genericScreen is NCombatPileCardSelectScreen
            && AccessTools.Field(typeof(NCombatPileCardSelectScreen), "_pile")?.GetValue(_genericScreen) is CardPile nativePile
            ? nativePile.Type : PileType.None;
        return FromCards(token, _genericScreen.GetType().Name, options.Prompt, options.MinSelect, options.MaxSelect,
            options.Cancelable, SelectCandidates(), pile);
    }

    private static SimProtocol.Selection FromCards(object token, string screen, LocString? prompt,
        int min, int max, bool cancelable, List<CardModel> cards, PileType pile)
    {
        JsonArray candidates = new();
        foreach (CardModel card in cards)
        {
            JsonObject candidate = SimState.DetailedCard(card, pile);
            candidate["index"] = candidates.Count;
            candidate["handle"] = pile == PileType.Draw
                ? $"draw#{candidates.Count}:{card.Id.Entry}:{card.CurrentUpgradeLevel}" : SimState.CardHandle(card);
            if (pile == PileType.Draw) candidate.Remove("cardInstanceId");
            candidates.Add(candidate);
        }
        return new(token, screen, SimState.Render(prompt), Math.Min(min, cards.Count), Math.Min(max, cards.Count), false,
            cancelable, candidates, cards, min, max, pile, prompt);
    }

    private static bool CanSkip(Godot.Node screen) => AccessTools.Field(screen.GetType(), "_canSkip")?.GetValue(screen) is true;

    private static Task? _treasureOpening;
    private static NTreasureRoom? _treasureNode;
    private static bool _treasureSkipped;
    private static bool TreasureCurrent => _treasureNode != null
        && _treasureNode == MegaCrit.Sts2.Core.Nodes.NRun.Instance?.TreasureRoom
        && CurrentRoom() is TreasureRoom;
    internal static bool NativeTreasurePending => TreasureCurrent && !_treasureSkipped
        && _treasureOpening is { IsCompleted: false };
    private static bool TreasureTransitioning => NativeTreasurePending && TreasureOffers == null;

    private static IReadOnlyList<RelicModel>? TreasureOffers => TreasureCurrent && !_treasureSkipped
        && AccessTools.Field(typeof(NTreasureRoom), "_isRelicCollectionOpen")?.GetValue(_treasureNode) is true
        ? RunManager.Instance.TreasureRoomRelicSynchronizer.CurrentRelics : null;

    private static void TrackTreasureOpening(NTreasureRoom __instance, Task __result)
    {
        _treasureNode = __instance;
        _treasureSkipped = false;
        _treasureOpening = __result;
    }

    private static JsonObject PickTreasureRelic(int? index)
    {
        var manager = RunManager.Instance;
        manager.TreasureRoomRelicSynchronizer.PickRelicLocally(index);
        if (index == null)
        {
            // Singleplayer's native skip leaves the relic picker pending until room exit.
            _treasureSkipped = true;
            SimProtocol.Track(manager.ProceedFromTerminalRewardsScreenAsync());
        }
        else if (_treasureOpening != null)
        {
            SimProtocol.Track(_treasureOpening);
        }
        return SimProtocol.Done();
    }

    internal static void AddRoomActions(string awaiting, List<SimProtocol.LegalAction> actions, RunState run, bool captureSpire, ref object? context)
    {
        void Add(string kind, string key, JsonObject parameters, Func<JsonObject> execute, object? model = null, int slot = -1) =>
            actions.Add(new(kind, kind + ":" + key, parameters, execute, model, slot));

        switch (awaiting)
        {
            case "card" when _cardScreen is { } screen:
                var options = (IReadOnlyList<CardCreationResult>?)AccessTools.Field(typeof(NCardRewardSelectionScreen), "_options")?.GetValue(screen)
                    ?? Array.Empty<CardCreationResult>();
                var alternatives = (IReadOnlyList<CardRewardAlternative>?)AccessTools.Field(typeof(NCardRewardSelectionScreen), "_extraOptions")?.GetValue(screen)
                    ?? Array.Empty<CardRewardAlternative>();
                if (captureSpire) context = new CardRewardContext
                {
                    Reward = _rewardSet?.Rewards.OfType<CardReward>().FirstOrDefault(reward =>
                        options.Any(option => reward.Cards.Contains(option.Card))),
                    Options = options, Alternatives = alternatives,
                };
                for (int i = 0; i < options.Count; i++)
                {
                    int index = i;
                    CardModel card = options[i].Card;
                    JsonObject detail = SimState.DetailedCard(card, PileType.None);
                    detail["index"] = index;
                    Add("card_take", SimState.CardHandle(card), detail, () => PickRewardCard(screen, index), card, i);
                }
                for (int i = 0; i < alternatives.Count; i++)
                {
                    int index = options.Count + i;
                    string id = alternatives[i].OptionId;
                    Add("card_alternative", id, new JsonObject { ["id"] = id, ["index"] = i, ["title"] = SimState.Render(alternatives[i].Title) }, () => PickRewardCard(screen, index), alternatives[i], i);
                }
                break;
            case "reward" when TreasureOffers is { } relics:
                if (captureSpire) context = new TreasureContext { Room = (TreasureRoom)run.CurrentRoom!, Relics = relics };
                for (int i = 0; i < relics.Count; i++)
                {
                    int index = i;
                    RelicModel relic = relics[i];
                    Add("reward_take", $"treasure:{i}:{relic.Id.Entry}", new JsonObject
                    {
                        ["index"] = i, ["type"] = "RelicReward", ["relic"] = relic.Id.Entry,
                        ["title"] = SimState.Render(relic.Title),
                        ["renderedDesc"] = SimState.Render(relic.DynamicDescription),
                    }, () => PickTreasureRelic(index), relic, i);
                }
                Add("reward_skip", "treasure", new JsonObject(), () => PickTreasureRelic(null));
                break;
            case "reward" when _rewardSet is { } rewards:
                if (captureSpire) context = new RewardContext { Set = rewards, Terminal = run.CurrentRoom is CombatRoom { IsPreFinished: true } };
                for (int i = 0; i < rewards.Rewards.Count; i++)
                {
                    int index = i;
                    Reward reward = rewards.Rewards[i];
                    if (reward.SuccessfullySelected || reward is PotionReward && !run.Players[0].HasOpenPotionSlots) continue;
                    string type = reward.GetType().Name;
                    JsonObject detail = new() { ["index"] = i, ["type"] = type };
                    switch (reward)
                    {
                        case GoldReward gold: detail["gold"] = gold.Amount; break;
                        case RelicReward relic: detail["relic"] = relic.Relic?.Id.Entry; detail["title"] = SimState.Render(relic.Relic?.Title); break;
                        case PotionReward potion: detail["potion"] = potion.Potion?.Id.Entry; detail["title"] = SimState.Render(potion.Potion?.Title); break;
                        case CardReward card:
                            detail["cards"] = new JsonArray(card.Cards.Select(model => (JsonNode)SimState.DetailedCard(model, PileType.None)).ToArray());
                            break;
                    }
                    Add("reward_take", $"{i}:{type}", detail, () => TakeRewardNow(index), reward, i);
                }
                actions.Add(new("reward_skip", "reward_skip", new JsonObject(), SkipRewards));
                break;
            case "map":
                foreach (MapPoint point in ReachableMapPoints(run).OrderBy(point => point.coord.row).ThenBy(point => point.coord.col))
                {
                    var coord = point.coord;
                    Add("map_go", $"{coord.col},{coord.row}",
                        new JsonObject { ["col"] = coord.col, ["row"] = coord.row, ["type"] = point.PointType.ToString() },
                        () => GoTo(coord.col, coord.row), point);
                }
                break;
            case "event" when CurrentRoom() is EventRoom { LocalMutableEvent: { IsFinished: true } finishedEvent }:
                if (captureSpire) context = finishedEvent;
                var proceed = new EventOption(finishedEvent, NEventRoom.Proceed, "PROCEED", false, true);
                Add("event_choose", "PROCEED", new JsonObject
                {
                    ["index"] = 0, ["id"] = "PROCEED", ["title"] = SimState.Render(proceed.Title),
                    ["renderedDesc"] = SimState.Render(proceed.Description), ["proceed"] = true,
                }, () =>
                {
                    SimProtocol.Track(NEventRoom.Proceed());
                    return SimProtocol.Done();
                });
                break;
            case "event" when CurrentRoom() is EventRoom { LocalMutableEvent: { } model }:
                if (captureSpire) context = model;
                for (int i = 0; i < model.CurrentOptions.Count; i++)
                {
                    int index = i;
                    EventOption option = model.CurrentOptions[i];
                    if (option.IsLocked || option.WasChosen && AccessTools.Property(typeof(EventOption), "DisableOnChosen").GetValue(option) is true) continue;
                    Add("event_choose", $"{i}:{option.TextKey}", new JsonObject
                    {
                        ["index"] = i, ["id"] = option.TextKey, ["title"] = RenderEventText(() => option.Title, model),
                        ["renderedDesc"] = RenderEventText(() => option.Description, model), ["proceed"] = option.IsProceed,
                    }, () => ChooseEvent(index), option, i);
                }
                break;
            case "rest" when CurrentRoom() is RestSiteRoom rest:
                if (captureSpire) context = new RestContext { Options = rest.Options };
                for (int i = 0; i < rest.Options.Count; i++)
                {
                    int index = i;
                    var option = rest.Options[i];
                    if (!option.IsEnabled) continue;
                    Add("rest_choose", option.OptionId, new JsonObject
                    {
                        ["index"] = i, ["id"] = option.OptionId, ["title"] = SimState.Render(option.Title),
                        ["renderedDesc"] = SimState.Render(option.Description),
                    }, () => ChooseRestNow(index), option, i);
                }
                break;
            case "shop" when ShopInventory() is { } inventory:
                if (captureSpire) context = new ShopContext { Inventory = inventory };
                var entries = inventory.AllEntries;
                for (int i = 0; i < entries.Count; i++)
                {
                    int index = i;
                    var entry = entries[i];
                    if (!entry.IsStocked || !entry.EnoughGold
                        || entry is MerchantPotionEntry && !run.Players[0].HasOpenPotionSlots) continue;
                    string id = EntryId(entry);
                    JsonObject detail = new()
                    {
                        ["index"] = i, ["id"] = id, ["cost"] = entry.Cost,
                        ["entryType"] = entry switch
                        {
                            MerchantCardEntry => "card",
                            MerchantRelicEntry => "relic",
                            MerchantPotionEntry => "potion",
                            MerchantCardRemovalEntry => "card_removal",
                            _ => "other",
                        },
                        ["renderedDesc"] = ShopDescription(entry),
                        ["title"] = entry switch
                        {
                            MerchantCardEntry merchantCard => SimState.Render(merchantCard.CreationResult?.Card?.TitleLocString),
                            MerchantRelicEntry relic => SimState.Render(relic.Model?.Title),
                            MerchantPotionEntry potion => SimState.Render(potion.Model?.Title),
                            _ => "",
                        },
                    };
                    if (entry is MerchantCardEntry cardEntry && cardEntry.CreationResult?.Card is { } card)
                    {
                        detail["cardType"] = card.Type.ToString();
                        detail["energyCost"] = card.EnergyCost.GetAmountToSpend();
                        detail["costsX"] = card.EnergyCost.CostsX;
                        detail["starCost"] = card.GetStarCostWithModifiers();
                        detail["upgrade"] = card.CurrentUpgradeLevel;
                        detail["targetType"] = card.TargetType.ToString();
                        detail["rarity"] = card.Rarity.ToString();
                    }
                    else if (entry is MerchantRelicEntry relicEntry && relicEntry.Model is { } relicModel)
                    {
                        detail["rarity"] = relicModel.Rarity.ToString();
                    }
                    else if (entry is MerchantPotionEntry potionEntry && potionEntry.Model is { } potionModel)
                    {
                        detail["rarity"] = potionModel.Rarity.ToString();
                    }
                    Add("shop_buy", $"{i}:{id}", detail, () => BuyShop(index), entry, i);
                }
                actions.Add(new("shop_leave", "shop_leave", new JsonObject(), LeaveShop));
                break;
            case "treasure" when MegaCrit.Sts2.Core.Nodes.NRun.Instance?.TreasureRoom != null:
                if (captureSpire) context = new TreasureContext { Room = (TreasureRoom)run.CurrentRoom! };
                actions.Add(new("treasure_open", "treasure_open", new JsonObject(), OpenTreasure));
                break;
            case "act":
                actions.Add(new("act_proceed", "act_proceed", new JsonObject { ["actIndex"] = run.CurrentActIndex }, () => ProceedAct()));
                break;
        }
    }

    private static string RenderEventText(Func<LocString?> readText, EventModel model)
    {
        try
        {
            if (readText() is not { } value) return "";
            var copy = new LocString(value.LocTable, value.LocEntryKey);
            foreach (var (key, variable) in value.Variables) copy.AddObj(key, variable);
            model.DynamicVars.AddTo(copy);
            return SimState.Render(copy);
        }
        catch (Exception)
        {
            return "";
        }
    }

    internal static JsonObject ObserveMap(RunState run)
    {
        var map = run.Map;
        IEnumerable<MapPoint> points = map.GetAllMapPoints();
        if (map.StartingMapPoint is MapPoint start) points = points.Append(start);
        if (map.BossMapPoint is MapPoint boss) points = points.Append(boss);
        if (map.SecondBossMapPoint is MapPoint secondBoss) points = points.Append(secondBoss);
        var unique = points.DistinctBy(point => point.coord)
            .OrderBy(point => point.coord.row)
            .ThenBy(point => point.coord.col)
            .ToArray();
        JsonArray nodes = new();
        foreach (MapPoint point in unique)
        {
            JsonArray children = new();
            foreach (MapPoint child in point.Children.DistinctBy(child => child.coord)
                .OrderBy(child => child.coord.row).ThenBy(child => child.coord.col))
                children.Add(new JsonArray(child.coord.col, child.coord.row));
            nodes.Add(new JsonObject
            {
                ["col"] = point.coord.col,
                ["row"] = point.coord.row,
                ["type"] = point.PointType.ToString(),
                ["children"] = children,
            });
        }
        return new JsonObject
        {
            ["actIndex"] = run.CurrentActIndex,
            ["currentCoord"] = run.CurrentMapCoord is { } current
                ? new JsonArray(current.col, current.row)
                : null,
            ["bossCoord"] = map.BossMapPoint is MapPoint first
                ? new JsonArray(first.coord.col, first.coord.row)
                : null,
            ["secondBossCoord"] = map.SecondBossMapPoint is MapPoint second
                ? new JsonArray(second.coord.col, second.coord.row)
                : null,
            ["nodes"] = nodes,
        };
    }

    internal static JsonObject? ObserveEvent()
    {
        try
        {
            if (CurrentRoom() is not EventRoom { LocalMutableEvent: { } model }) return null;
            return new JsonObject
            {
                ["id"] = SimState.SafeId(model),
                ["title"] = RenderEventText(() => model.Title, model),
                ["description"] = RenderEventText(() => model.Description, model),
                ["finished"] = model.IsFinished,
            };
        }
        catch (Exception)
        {
            return null;
        }
    }

    private static string ShopDescription(MerchantEntry entry) => entry switch
    {
        MerchantCardEntry { CreationResult.Card: { } card } => SimState.DescribeCard(card, PileType.None),
        MerchantPotionEntry { Model: { } potion } => SimState.Render(potion.DynamicDescription),
        MerchantRelicEntry { Model: { } relic } => SimState.Render(relic.DynamicDescription),
        _ => SimState.Render(new LocString("gameplay_ui", "COMBAT_REWARD_CARD_REMOVAL")),
    };

    private static JsonObject PickRewardCard(NCardRewardSelectionScreen screen, int index) =>
        CompleteCardChoice(screen, index) ? SimProtocol.Done() : Fail("Card reward is not awaiting a pick");
}
