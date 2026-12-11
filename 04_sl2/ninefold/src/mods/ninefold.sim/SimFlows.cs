using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.Json.Nodes;
using System.Threading.Tasks;
using HarmonyLib;
using MegaCrit.Sts2.Core.CardSelection;
using MegaCrit.Sts2.Core.Combat;
using MegaCrit.Sts2.Core.GameActions;
using MegaCrit.Sts2.Core.Entities.CardRewardAlternatives;
using MegaCrit.Sts2.Core.Entities.Creatures;
using MegaCrit.Sts2.Core.Entities.Players;
using MegaCrit.Sts2.Core.Entities.Merchant;
using MegaCrit.Sts2.Core.Entities.RestSite;
using MegaCrit.Sts2.Core.Multiplayer.Game;
using MegaCrit.Sts2.Core.Entities.Cards;
using MegaCrit.Sts2.Core.Events;
using MegaCrit.Sts2.Core.Models.Events;
using MegaCrit.Sts2.Core.Helpers;
using MegaCrit.Sts2.Core.Logging;
using MegaCrit.Sts2.Core.Map;
using MegaCrit.Sts2.Core.Models;
using MegaCrit.Sts2.Core.Nodes.Screens;
using MegaCrit.Sts2.Core.Nodes.Screens.Map;
using MegaCrit.Sts2.Core.Nodes.Screens.CardSelection;
using MegaCrit.Sts2.Core.Nodes.Combat;
using MegaCrit.Sts2.Core.Nodes.Rooms;
using MegaCrit.Sts2.Core.Nodes.Screens.Overlays;
using MegaCrit.Sts2.Core.Rewards;
using MegaCrit.Sts2.Core.Rooms;
using MegaCrit.Sts2.Core.Runs;

namespace Ninefold.Sim;

/// <summary>
/// Non-combat flows: rewards (including card choice), map voting, events, rest sites and potions.
/// These all live behind private synchronisers or overlay screens, so the current screen /
/// option list is cached from patches rather than re-derived by reflection each call.
/// </summary>
public static partial class SimFlows
{
    private static RewardsSet? _rewardSet;
    private static NRewardsScreen? _rewardScreen;
    private static NCardRewardSelectionScreen? _cardScreen;
    private static List<CardModel> _cardOptions = new();
    private static Godot.Node? _genericScreen;
    private static System.Reflection.FieldInfo? _genericCards;
    private static System.Reflection.FieldInfo? _genericSource;
    private static NPlayerHand? _handSelection;
    private static NOverlayStack? _observedOverlays;
    private static System.Reflection.FieldInfo? _cardSource;
    private static MapCoord? _pendingVote;
    private static MerchantRoom? _leftShop;
    private static DateTime _lastSweep;

    private static readonly List<Task> RelicDisplayTasks = new();

    internal static bool RelicDisplayPending
    {
        get
        {
            RelicDisplayTasks.RemoveAll(task => task.IsCompleted);
            return RelicDisplayTasks.Count != 0;
        }
    }

    private static void TrackRelicDisplay(Task __result) => RelicDisplayTasks.Add(__result);

    public static void Patch(Harmony harmony)
    {
        PatchShow<NCardRewardSelectionScreen>(harmony, nameof(CardScreenOpened));
        PatchShow<NRewardsScreen>(harmony, nameof(RewardsScreenOpened));
        PatchShow<NChooseABundleSelectionScreen>(harmony, nameof(GenericScreenOpened));
        PatchAllSelectionScreens(harmony);
        PatchExitTree(harmony);

        var endCombat = AccessTools.GetDeclaredMethods(typeof(CombatManager))
            .Single(method => method.Name == "EndCombatInternal" && method.GetParameters().Length == 1);
        harmony.Patch(endCombat, postfix: new HarmonyMethod(AccessTools.Method(typeof(SimFlows), nameof(TrackCombatEnd))));
        harmony.Patch(AccessTools.Method(typeof(NCombatUi), "ShowRewards"),
            postfix: new HarmonyMethod(AccessTools.Method(typeof(SimFlows), nameof(TrackRewardPresentation))));
        harmony.Patch(AccessTools.Method(typeof(NTreasureRoom), "OpenChest"),
            postfix: new HarmonyMethod(AccessTools.Method(typeof(SimFlows), nameof(TrackTreasureOpening))));
        harmony.Patch(AccessTools.Method(typeof(RunManager), nameof(RunManager.EnterNextAct)),
            postfix: new HarmonyMethod(AccessTools.Method(typeof(SimFlows), nameof(TrackActTransition))));

        // These native fire-and-forget animations also change DisplayAmount and
        // Status. Await their real completion before publishing a stable boundary.
        foreach (Type type in typeof(RelicModel).Assembly.GetTypes().Where(type => type.IsSubclassOf(typeof(RelicModel))))
        {
            var activate = AccessTools.DeclaredMethod(type, "DoActivateVisuals");
            if (activate?.ReturnType == typeof(Task))
                harmony.Patch(activate, postfix: new HarmonyMethod(AccessTools.Method(typeof(SimFlows), nameof(TrackRelicDisplay))));
        }

        PatchEventTrace(harmony);
        harmony.Patch(AccessTools.Method(typeof(EventSynchronizer), "ChooseOrFinish"),
            postfix: new HarmonyMethod(AccessTools.Method(typeof(SimFlows), nameof(TrackEventChoice))));
        PatchModalTrace(harmony);
        PatchOverlayTrace(harmony);
    }

    private static void PatchExit<T>(Harmony harmony, string postfixName) where T : Godot.Node
    {
        System.Reflection.MethodInfo? target = AccessTools.Method(typeof(T), "_ExitTree");
        if (target == null)
        {
            return;
        }

        harmony.Patch(target, postfix: new HarmonyMethod(AccessTools.Method(typeof(SimFlows), postfixName)));
    }

    /// <summary>Single patch on the declared virtual; dispatches by concrete screen type.</summary>
    private static void PatchExitTree(Harmony harmony)
    {
        System.Reflection.MethodInfo postfix = AccessTools.Method(typeof(SimFlows), nameof(NodeExiting));
        foreach (Type type in new[] { typeof(NRewardsScreen), typeof(NCardRewardSelectionScreen), typeof(NCardGridSelectionScreen), typeof(NChooseACardSelectionScreen), typeof(NChooseABundleSelectionScreen) })
        {
            System.Reflection.MethodInfo? exit = AccessTools.DeclaredMethod(type, "_ExitTree");
            if (exit != null)
            {
                harmony.Patch(exit, postfix: new HarmonyMethod(postfix));
            }
        }
    }

    private static void NodeExiting(Godot.Node __instance)
    {
        switch (__instance)
        {
            case NRewardsScreen rewards:
                RewardsScreenClosed(rewards);
                break;
            case NCardRewardSelectionScreen cards:
                CardScreenClosed(cards);
                break;
            case var _ when _genericScreen == __instance:
                _genericScreen = null;
                break;
        }
    }

    private static void RewardsScreenClosed(NRewardsScreen instance)
    {
        if (_rewardScreen == instance)
        {
            _rewardSet = null;
            _rewardScreen = null;
        }
    }

    private static void CardScreenClosed(NCardRewardSelectionScreen instance)
    {
        if (_cardScreen == instance)
        {
            _cardScreen = null;
            _cardOptions.Clear();
        }
    }

    private static void PatchShow<T>(Harmony harmony, string postfixName)
    {
        System.Reflection.MethodInfo? target = AccessTools.Method(typeof(T), "ShowScreen");
        if (target == null)
        {
            Log.Warn($"[ninefold] {typeof(T).Name}.ShowScreen missing", 0);
            return;
        }

        harmony.Patch(target, postfix: new HarmonyMethod(AccessTools.Method(typeof(SimFlows), postfixName)));
    }

    /// <summary>Patch every <c>ICardSelectionScreen</c> factory so all card picks are answerable.</summary>
    private static void PatchAllSelectionScreens(Harmony harmony)
    {
        System.Reflection.MethodInfo postfix = AccessTools.Method(typeof(SimFlows), nameof(GenericScreenOpened));
        int patched = 0;
        foreach (Type type in typeof(ICardSelectionScreen).Assembly.GetTypes())
        {
            if (type.IsAbstract || !typeof(ICardSelectionScreen).IsAssignableFrom(type))
            {
                continue;
            }

            foreach (System.Reflection.MethodInfo method in type.GetMethods(
                         System.Reflection.BindingFlags.Public | System.Reflection.BindingFlags.Static))
            {
                if (method.Name != "ShowScreen")
                {
                    continue;
                }

                harmony.Patch(method, postfix: new HarmonyMethod(postfix));
                patched++;
            }
        }

        Log.Info($"[ninefold] patched {patched} card selection factories", 0);
    }

    /// <summary>Any screen that resolves through a <c>_completionSource</c> of chosen cards.</summary>
    private static void PatchGeneric<T>(Harmony harmony) where T : Godot.Node
    {
        System.Reflection.MethodInfo? target = AccessTools.Method(typeof(T), "ShowScreen");
        if (target == null)
        {
            Log.Warn($"[ninefold] {typeof(T).Name}.ShowScreen missing", 0);
            return;
        }

        harmony.Patch(target, postfix: new HarmonyMethod(AccessTools.Method(typeof(SimFlows), nameof(GenericScreenOpened))));
    }

    private static void PatchEventTrace(Harmony harmony)
    {
        foreach (string name in new[] { "ChooseLocalOption", "ChooseOptionForEvent", "ChooseOptionForSharedEvent", "PlayerVotedForSharedOptionIndex" })
        {
            System.Reflection.MethodInfo? method = AccessTools.Method(typeof(EventSynchronizer), name);
            if (method == null)
            {
                Log.Warn($"[ninefold] EventSynchronizer.{name} missing", 0);
                continue;
            }

            harmony.Patch(method, prefix: new HarmonyMethod(AccessTools.Method(typeof(SimFlows), nameof(EventTrace))));
        }
    }

    private static void PatchOverlayTrace(Harmony harmony)
    {
        var push = AccessTools.Method(typeof(NOverlayStack), nameof(NOverlayStack.Push));
        harmony.Patch(push, prefix: new HarmonyMethod(AccessTools.Method(typeof(SimFlows), nameof(OverlayPush))));
        var sync = new HarmonyMethod(AccessTools.Method(typeof(SimFlows), nameof(SyncActiveSelection)));
        harmony.Patch(AccessTools.Method(typeof(NOverlayStack), nameof(NOverlayStack.HideOverlays)), postfix: sync);
        harmony.Patch(AccessTools.Method(typeof(NOverlayStack), nameof(NOverlayStack.ShowOverlays)), postfix: sync);
    }

    private static void ObserveOverlayStack(NOverlayStack? stack)
    {
        if (ReferenceEquals(_observedOverlays, stack)) return;
        if (_observedOverlays != null) _observedOverlays.Changed -= SyncActiveSelection;
        _observedOverlays = stack;
        if (stack != null) stack.Changed += SyncActiveSelection;
    }

    private static void SyncActiveSelection()
    {
        if (_genericScreen != null && !Godot.GodotObject.IsInstanceValid(_genericScreen)) _genericScreen = null;
        if (_observedOverlays?.Peek() is Godot.Node top && top != _genericScreen
            && top is NCardGridSelectionScreen or NChooseACardSelectionScreen or NChooseABundleSelectionScreen)
            GenericScreenOpened(top);
    }

    private static void PatchModalTrace(Harmony harmony)
    {
        System.Reflection.MethodInfo? add = AccessTools.Method(typeof(MegaCrit.Sts2.Core.Nodes.CommonUi.NModalContainer), "Add");
        if (add == null)
        {
            return;
        }

        harmony.Patch(add, prefix: new HarmonyMethod(AccessTools.Method(typeof(SimFlows), nameof(ModalAdd))));
    }

    private static void ModalAdd(MegaCrit.Sts2.Core.Nodes.CommonUi.NModalContainer __instance, Godot.Node? modalToCreate)
    {
        if (SimHost.NativeOwnsWrites || __instance.OpenModal == null)
        {
            return;
        }

        // The stock Add bails out when something is still open, which silently drops the new modal and
        // later segfaults. Drop the stale one and let the call continue instead.
        Log.Info($"[ninefold] modal replace {__instance.OpenModal.GetType().Name} -> {modalToCreate?.GetType().Name ?? "null"}", 0);
        try
        {
            __instance.Clear();
        }
        catch (Exception ex)
        {
            Log.Warn("[ninefold] modal clear failed: " + ex.Message, 0);
        }
    }

    private static void OverlayPush(NOverlayStack __instance, Godot.Node? screen)
    {
        ObserveOverlayStack(__instance);
        Log.Info($"[ninefold] overlay push {screen?.GetType().Name ?? "null"} stack={(NOverlayStack.Instance != null)}", 0);
        // Pile and deck picks open straight through the overlay stack, without a ShowScreen factory.
        if (screen is not NCardGridSelectionScreen grid)
        {
            return;
        }

        System.Reflection.FieldInfo? cards = AccessTools.Field(grid.GetType(), "_cards")
                                            ?? AccessTools.Field(typeof(NCardGridSelectionScreen), "_cards");
        System.Reflection.FieldInfo? source = AccessTools.Field(grid.GetType(), "_completionSource")
                                             ?? AccessTools.Field(typeof(NCardGridSelectionScreen), "_completionSource");
        if (cards == null || source == null)
        {
            return;
        }

        _genericScreen = screen;
        _genericCards = cards;
        _genericSource = source;
        Log.Info($"[ninefold] overlay selection {screen.GetType().Name}", 0);
    }

    private static void EventTrace(System.Reflection.MethodBase __originalMethod, object[] __args)
    {
        Log.Info($"[ninefold] {__originalMethod.Name}({string.Join(", ", __args)})", 0);
    }

    private static void TrackEventChoice(EventModel eventModel, Task __result)
    {
        // Event continuations can update pages or wait for a nested card/reward prompt.
        // SimProtocol tracks the parent until the continuation completes, while exposing
        // nested prompts as child decisions instead of blocking the runner.
        SimProtocol.TrackEventTransition(__result);
    }

    /// <summary>Covers every <c>NCardGridSelectionScreen</c> subclass (deck upgrade, transform, pile picks).</summary>
    private static void PatchGridReady(Harmony harmony)
    {
        System.Reflection.MethodInfo? ready = AccessTools.Method(typeof(NCardGridSelectionScreen), "_Ready");
        if (ready == null)
        {
            Log.Warn("[ninefold] NCardGridSelectionScreen._Ready missing", 0);
            return;
        }

        harmony.Patch(ready, prefix: new HarmonyMethod(AccessTools.Method(typeof(SimFlows), nameof(GridScreenReadyEnter))), postfix: new HarmonyMethod(AccessTools.Method(typeof(SimFlows), nameof(GridScreenReady))));

    }

    private static void GridScreenReadyEnter(NCardGridSelectionScreen __instance)
    {
        Log.Info($"[ninefold] _Ready enter {__instance.GetType().Name} insideTree={__instance.IsInsideTree()} grid={(AccessTools.Field(__instance.GetType(), "_grid")?.GetValue(__instance) != null)}", 0);
    }

    private static void GridScreenReady(NCardGridSelectionScreen __instance)
    {
        _genericScreen = __instance;
        _genericCards = AccessTools.Field(__instance.GetType(), "_cards")
                        ?? AccessTools.Field(typeof(NCardGridSelectionScreen), "_cards");
        _genericSource = AccessTools.Field(typeof(NCardGridSelectionScreen), "_completionSource");
        Log.Info($"[ninefold] grid selection {__instance.GetType().Name}", 0);
    }

    private static void GenericScreenOpened(Godot.Node? __result)
    {
        if (__result == null || __result is NCardRewardSelectionScreen)
        {
            return;
        }

        if (__result is NCardGridSelectionScreen grid)
        {
            _genericCards = AccessTools.Field(__result.GetType(), "_cards")
                            ?? AccessTools.Field(typeof(NCardGridSelectionScreen), "_cards");
        }
        else if (__result is NChooseACardSelectionScreen)
        {
            _genericCards = AccessTools.Field(__result.GetType(), "_cards");
        }
        else if (__result is NChooseABundleSelectionScreen)
        {
            _genericCards = AccessTools.Field(__result.GetType(), "_bundles");
        }
        else
        {
            return;
        }

        _genericScreen = __result;
        _genericSource = AccessTools.Field(__result.GetType(), "_completionSource");
        Log.Info($"[ninefold] card selection screen {__result.GetType().Name}", 0);
    }

    private static CardSelectorPrefs? GenericPrefs()
    {
        if (_genericScreen == null)
        {
            return null;
        }

        System.Reflection.FieldInfo? prefs = AccessTools.Field(_genericScreen.GetType(), "_prefs");
        if (prefs?.GetValue(_genericScreen) is CardSelectorPrefs value)
        {
            return value;
        }

        return null;
    }

    /// <summary>Pile screens keep their candidates in a CardPile, every other screen in _cards.</summary>
    private static List<CardModel> SelectCandidates()
    {
        if (_genericScreen is NChooseACardSelectionScreen chooseCard
            && _genericCards?.GetValue(chooseCard) is System.Collections.IEnumerable chooseCards)
        {
            return chooseCards.OfType<CardModel>().ToList();
        }

        if (_genericScreen is NChooseABundleSelectionScreen bundleScreen
            && _genericCards?.GetValue(bundleScreen) is System.Collections.IEnumerable bundles)
        {
            return bundles.Cast<object>().SelectMany(bundle => ((System.Collections.IEnumerable)bundle).OfType<CardModel>()).ToList();
        }

        if (_genericScreen is not NCardGridSelectionScreen screen)
        {
            return new List<CardModel>();
        }

        if (_genericScreen is NCombatPileCardSelectScreen pileScreen)
        {
            CardPile? pile = AccessTools.Field(pileScreen.GetType(), "_pile")?.GetValue(pileScreen) as CardPile;
            if (pile == null)
            {
                return new List<CardModel>();
            }

            Func<CardModel, bool>? filter = AccessTools.Field(pileScreen.GetType(), "_filter")?.GetValue(pileScreen) as Func<CardModel, bool>;
            IEnumerable<CardModel> cardsInPile = pile.Cards.Where(c => filter?.Invoke(c) ?? true);
            if (pile.Type == PileType.Draw)
                cardsInPile = cardsInPile.OrderBy(card => card.Rarity).ThenBy(card => card.Id.Entry, StringComparer.Ordinal)
                    .ThenBy(card => card.CurrentUpgradeLevel).ThenBy(card => card.Enchantment?.Id.Entry, StringComparer.Ordinal);
            return cardsInPile.ToList();
        }

        if (_genericCards?.GetValue(screen) is not System.Collections.IEnumerable cards)
        {
            return new List<CardModel>();
        }

        return cards.OfType<CardModel>().ToList();
    }

    public static JsonObject ListSelect()
    {
        NPlayerHand? hand = NCombatRoom.Instance?.Ui?.Hand;
        if (hand?.IsInCardSelection == true)
        {
            _handSelection = hand;
            List<CardModel> handCards = HandSelectionCandidates(hand);
            CardSelectorPrefs handPrefs = (CardSelectorPrefs)(AccessTools.Field(typeof(NPlayerHand), "_prefs")?.GetValue(hand) ?? default(CardSelectorPrefs));
            return SelectListResult("NPlayerHand", handCards, handPrefs, includeRequireConfirm: false);
        }

        if (_genericScreen == null)
        {
            return Fail("no card selection open");
        }

        List<CardModel> candidates = SelectCandidates();
        CardSelectorPrefs? prefs = GenericPrefs();
        if (_genericScreen is NChooseABundleSelectionScreen bundle)
        {
            System.Collections.IEnumerable bundleList = (System.Collections.IEnumerable)(_genericCards?.GetValue(bundle) ?? Array.Empty<object>());
            JsonArray options = new();
            int bundleIndex = 0;
            foreach (object cards in bundleList)
            {
                JsonArray bundleCards = new();
                foreach (CardModel card in ((System.Collections.IEnumerable)cards).OfType<CardModel>())
                    bundleCards.Add(new JsonObject { ["id"] = card.Id.Entry, ["upgrade"] = card.CurrentUpgradeLevel });
                options.Add(new JsonObject { ["index"] = bundleIndex++, ["cards"] = bundleCards });
            }
            return new JsonObject { ["screen"] = bundle.GetType().Name, ["bundles"] = options, ["min"] = 1, ["max"] = 1, ["cancelable"] = (bool)(AccessTools.Field(bundle.GetType(), "_canSkip")?.GetValue(bundle) ?? false), ["ok"] = true };
        }
        if (_genericScreen is NChooseACardSelectionScreen chooseCard)
        {
            List<CardModel> cards = SelectCandidates();
            bool canSkip = (bool)(AccessTools.Field(chooseCard.GetType(), "_canSkip")?.GetValue(chooseCard) ?? false);
            JsonObject result = SelectListResult(chooseCard.GetType().Name, cards, default, includeRequireConfirm: false);
            result["min"] = 1;
            result["max"] = 1;
            result["cancelable"] = canSkip;
            return result;
        }
        return SelectListResult(_genericScreen.GetType().Name, candidates, prefs ?? default(CardSelectorPrefs));
    }

    private static JsonObject SelectListResult(string screenName, List<CardModel> candidates, CardSelectorPrefs prefs, bool includeRequireConfirm = true)
    {
        JsonArray items = new();
        int i = 0;
        foreach (CardModel model in candidates)
        {
            JsonObject entry = new() { ["index"] = i++, ["id"] = model.Id.Entry, ["type"] = model.Type.ToString(), ["cost"] = model.EnergyCost.CostsX ? -1 : model.EnergyCost.GetAmountToSpend() };
            if (model.CurrentUpgradeLevel > 0) entry["upgrade"] = model.CurrentUpgradeLevel;
            items.Add(entry);
        }

        JsonObject result = new()
        {
            ["screen"] = screenName,
            ["cards"] = items,
            ["min"] = prefs.MinSelect,
            ["max"] = prefs.MaxSelect,
            ["cancelable"] = prefs.Cancelable,
            ["ok"] = true,
        };

        if (includeRequireConfirm) result["requireConfirm"] = prefs.RequireManualConfirmation;
        try
        {
            if (prefs.Prompt is MegaCrit.Sts2.Core.Localization.LocString prompt)
            {
                result["prompt"] = prompt.GetFormattedText();
            }
        }
        catch
        {
            // prompt is cosmetic
        }

        return result;
    }

    private static List<CardModel> HandSelectionCandidates(NPlayerHand hand)
    {
        List<CardModel> cards = Me()?.PlayerCombatState?.Hand.Cards.ToList() ?? new List<CardModel>();
        if (AccessTools.Field(typeof(NPlayerHand), "_currentSelectionFilter")?.GetValue(hand) is Func<CardModel, bool> filter)
            cards = cards.Where(filter).ToList();
        return cards;
    }

    /// <summary>Submit one or many picks. Accepts index, or indices for multi-select screens.</summary>
    public static JsonObject TakeSelect(int index, JsonArray? indices)
    {
        if (NCombatRoom.Instance?.Ui?.Hand is NPlayerHand activeHand && activeHand.IsInCardSelection)
        {
            _handSelection = activeHand;
            return FinishHandSelection(activeHand, indices?.Where(n => n != null).Select(n => n!.GetValue<int>()).ToList() ?? new List<int> { index });
        }
        if (_genericScreen == null)
        {
            return Fail("no card selection open");
        }

        if (_genericScreen is NChooseABundleSelectionScreen bundleScreen)
        {
            int bundleIndex = indices?.FirstOrDefault()?.GetValue<int>() ?? index;
            return FinishBundleSelection(bundleScreen, bundleIndex);
        }
        List<CardModel> options = SelectCandidates();
        CardSelectorPrefs? prefs = GenericPrefs();
        List<int> wanted = indices?.Where(node => node != null).Select(node => node!.GetValue<int>()).ToList()
                           ?? new List<int>();
        if (wanted.Count == 0 && indices == null)
        {
            wanted.Add(index);
        }

        foreach (int pick in wanted)
        {
            if (pick < 0 || pick >= options.Count)
            {
                return Fail($"index out of range (0..{options.Count - 1})");
            }
        }

        if (prefs is { } bounds && _genericScreen is not NCombatPileCardSelectScreen
            && (wanted.Count < Math.Min(bounds.MinSelect, options.Count) || wanted.Count > bounds.MaxSelect))
        {
            return Fail($"need {bounds.MinSelect}..{bounds.MaxSelect} cards, got {wanted.Count}");
        }

        CardModel[] picked = wanted.Select(i => options[i]).ToArray();
        if (!FinishSelection(picked))
        {
            return Fail("screen not awaiting a selection");
        }

        JsonArray ids = new(picked.Select(card => (JsonNode?)JsonValue.Create(card.Id.Entry)).ToArray());
        return new JsonObject { ["picked"] = ids, ["indices"] = string.Join(',', wanted), ["ok"] = true };
    }

    public static JsonObject CancelSelect()
    {
        if (NCombatRoom.Instance?.Ui?.Hand is NPlayerHand activeHand && activeHand.IsInCardSelection)
        {
            CardSelectorPrefs prefs = (CardSelectorPrefs)(AccessTools.Field(typeof(NPlayerHand), "_prefs")?.GetValue(activeHand) ?? default(CardSelectorPrefs));
            if (!prefs.Cancelable) return Fail("selection cannot be canceled");
            return CompleteHandSelection(activeHand, Array.Empty<CardModel>()) ? new JsonObject { ["canceled"] = true, ["ok"] = true } : Fail("screen not awaiting a selection");
        }
        if (_genericScreen == null)
        {
            return Fail("no card selection open");
        }

        if (_genericScreen is NChooseACardSelectionScreen || _genericScreen is NChooseABundleSelectionScreen)
        {
            bool canSkip = (bool)(AccessTools.Field(_genericScreen.GetType(), "_canSkip")?.GetValue(_genericScreen) ?? false);
            if (!canSkip) return Fail("selection cannot be canceled");
            if (_genericScreen is NChooseACardSelectionScreen choose) return CompleteChooseCard(choose, Array.Empty<CardModel>()) ? new JsonObject { ["canceled"] = true, ["ok"] = true } : Fail("screen not awaiting a selection");
            return FinishBundleSelection((NChooseABundleSelectionScreen)_genericScreen, -1);
        }

        if (GenericPrefs()?.Cancelable != true)
        {
            return Fail("selection cannot be canceled");
        }

        return FinishSelection(Array.Empty<CardModel>())
            ? new JsonObject { ["canceled"] = true, ["ok"] = true }
            : Fail("screen not awaiting a selection");
    }

    private static bool FinishSelection(CardModel[] picked)
    {
        if (_genericScreen is NChooseACardSelectionScreen chooseCard)
            return CompleteChooseCard(chooseCard, picked);

        if (_genericScreen is not NCardGridSelectionScreen screen
            || _genericSource?.GetValue(screen) is not TaskCompletionSource<IEnumerable<CardModel>> source
            || source.Task.IsCompleted
            || NOverlayStack.Instance is not { } overlays)
        {
            return false;
        }

        if (screen is NCombatPileCardSelectScreen pileScreen)
        {
            if (AccessTools.Field(typeof(NCombatPileCardSelectScreen), "_selectedCards")?.GetValue(pileScreen)
                    is not HashSet<CardModel> selected
                || AccessTools.Method(typeof(NCombatPileCardSelectScreen), "CompleteSelection", Type.EmptyTypes)
                    is not { } complete)
            {
                return false;
            }

            selected.Clear();
            selected.UnionWith(picked);
            complete.Invoke(pileScreen, null);
        }
        else
        {
            // The native close button completes with an empty list and removes the overlay.
            source.SetResult(picked);
            overlays.Remove(screen);
        }

        if (_genericScreen == screen) _genericScreen = null;

        return true;
    }

    private static bool CompleteChooseCard(NChooseACardSelectionScreen screen, CardModel[] picked)
    {
        if (_genericSource?.GetValue(screen) is not TaskCompletionSource<IEnumerable<CardModel>> source || !source.TrySetResult(picked)) return false;
        if (_genericScreen == screen) _genericScreen = null;
        return true;
    }

    private static JsonObject FinishBundleSelection(NChooseABundleSelectionScreen screen, int index)
    {
        if (_genericCards?.GetValue(screen) is not System.Collections.IEnumerable bundles || _genericSource?.GetValue(screen) is not { } source)
            return Fail("bundle options unavailable");
        object[] options = bundles.Cast<object>().ToArray();
        bool canSkip = (bool)(AccessTools.Field(screen.GetType(), "_canSkip")?.GetValue(screen) ?? false);
        if (index < 0 && !canSkip) return Fail("selection cannot be canceled");
        if (index >= options.Length) return Fail($"index out of range (0..{options.Length - 1})");
        if (source.GetType().GetProperty("Task")?.GetValue(source) is Task task && task.IsCompleted) return Fail("screen not awaiting a selection");
        Array result;
        if (index < 0) result = Array.CreateInstance(typeof(IReadOnlyList<CardModel>), 0);
        else
        {
            result = Array.CreateInstance(typeof(IReadOnlyList<CardModel>), 1);
            result.SetValue(options[index], 0);
        }
        System.Reflection.MethodInfo? setResult = source.GetType().GetMethod("TrySetResult");
        if (setResult?.Invoke(source, new object[] { result }) is not true) return Fail("screen not awaiting a selection");
        _genericScreen = null;
        return index < 0 ? new JsonObject { ["canceled"] = true, ["ok"] = true } : new JsonObject { ["picked"] = index, ["ok"] = true };
    }

    private static JsonObject FinishHandSelection(NPlayerHand hand, List<int> wanted)
    {
        List<CardModel> options = HandSelectionCandidates(hand);
        CardSelectorPrefs prefs = (CardSelectorPrefs)(AccessTools.Field(typeof(NPlayerHand), "_prefs")?.GetValue(hand) ?? default(CardSelectorPrefs));
        foreach (int pick in wanted) if (pick < 0 || pick >= options.Count) return Fail($"index out of range (0..{options.Count - 1})");
        int min = Math.Min(prefs.MinSelect, options.Count);
        if (wanted.Count < min || wanted.Count > prefs.MaxSelect) return Fail($"need {min}..{prefs.MaxSelect} cards, got {wanted.Count}");
        CardModel[] picked = wanted.Select(i => options[i]).ToArray();
        if (!CompleteHandSelection(hand, picked)) return Fail("screen not awaiting a selection");
        return new JsonObject { ["picked"] = new JsonArray(picked.Select(c => (JsonNode?)JsonValue.Create(c.Id.Entry)).ToArray()), ["ok"] = true };
    }

    private static bool CompleteHandSelection(NPlayerHand hand, CardModel[] picked)
    {
        if (AccessTools.Field(typeof(NPlayerHand), "_selectionCompletionSource")?.GetValue(hand) is not TaskCompletionSource<IEnumerable<CardModel>> source || !source.TrySetResult(picked)) return false;
        _handSelection = null;
        return true;
    }

    private static JsonObject CardDetail(CardModel card)
    {
        JsonObject detail = new() { ["id"] = card.Id.Entry, ["upgrade"] = card.CurrentUpgradeLevel, ["cost"] = card.EnergyCost.CostsX ? -1 : card.EnergyCost.GetAmountToSpend(), ["costsX"] = card.EnergyCost.CostsX, ["type"] = card.Type.ToString(), ["targetType"] = card.TargetType.ToString() };
        if (card.Enchantment != null) detail["enchantment"] = card.Enchantment.Id.Entry;
        return detail;
    }

    private static string SafeLocText(MegaCrit.Sts2.Core.Localization.LocString? value)
    {
        try { return value?.GetFormattedText() ?? ""; } catch { return ""; }
    }

    private static string SafeEventDescription(EventModel model)
    {
        try { return SafeLocText(model.Description); } catch { return ""; }
    }

    // ---------------------------------------------------------------- rewards

    private static void RewardsScreenOpened(NRewardsScreen? __result)
    {
        if (__result == null)
        {
            return;
        }

        _rewardScreen = __result;
        _rewardSet = AccessTools.Field(typeof(NRewardsScreen), "_rewardsSet")?.GetValue(__result) as RewardsSet;
        Log.Info($"[ninefold] rewards screen open rewards={_rewardSet?.Rewards.Count ?? -1}", 0);
    }

    internal static bool EventRewardPromptOpen => ScreenAvailable(_rewardScreen)
        && (_cardOptions.Count > 0 || _rewardSet == null || _rewardSet.Rewards.Any(reward => !reward.SuccessfullySelected));

    private static void CardScreenOpened(NCardRewardSelectionScreen? __result, IReadOnlyList<CardCreationResult>? __0)
    {
        if (__result == null)
        {
            return;
        }

        _cardScreen = __result;
        _cardSource = AccessTools.Field(__result.GetType(), "_completionSource");
        _cardOptions = (__0 ?? Array.Empty<CardCreationResult>()).Select(o => o.Card).ToList();
        Log.Info($"[ninefold] card reward open options={_cardOptions.Count}", 0);
    }

    public static JsonObject ListRewards()
    {
        if (_rewardSet == null)
        {
            return Fail("no reward screen");
        }

        JsonArray rewards = new();
        IReadOnlyList<Reward> list = _rewardSet.Rewards;
        for (int i = 0; i < list.Count; i++)
        {
            JsonObject item = new() { ["index"] = i, ["type"] = list[i].GetType().Name, ["taken"] = list[i].SuccessfullySelected };
            switch (list[i])
            {
                case GoldReward gold: item["gold"] = gold.Amount; break;
                case RelicReward relic when relic.Relic != null: item["relic"] = relic.Relic.Id.Entry; break;
                case PotionReward potion when potion.Potion != null: item["potion"] = potion.Potion.Id.Entry; break;
            }
            rewards.Add(item);
        }

        JsonArray cards = new();
        foreach (CardModel card in _cardOptions)
        {
            cards.Add(card.Id.Entry);
        }

        JsonArray cardDetails = new();
        foreach (CardModel card in _cardOptions)
        {
            JsonObject detail = CardDetail(card);
            cardDetails.Add(detail);
        }
        JsonArray extraOptions = new();
        if (_cardScreen != null && AccessTools.Field(typeof(NCardRewardSelectionScreen), "_extraOptions")?.GetValue(_cardScreen) is IReadOnlyList<CardRewardAlternative> extras)
            foreach (CardRewardAlternative option in extras) extraOptions.Add(new JsonObject { ["id"] = option.OptionId });
        return new JsonObject { ["rewards"] = rewards, ["cardOptions"] = cards, ["cardDetails"] = cardDetails, ["extraOptions"] = extraOptions, ["ok"] = true };
    }

    public static JsonObject TakeRewardNow(int index)
    {
        if (_rewardSet == null)
        {
            return Fail("no reward screen");
        }

        IReadOnlyList<Reward> list = _rewardSet.Rewards;
        if (index < 0 || index >= list.Count)
        {
            return Fail($"index out of range (0..{list.Count - 1})");
        }

        Reward reward = list[index];
        if (reward.SuccessfullySelected)
        {
            return Fail($"reward {index} already taken");
        }

        SimProtocol.Track(RunManager.Instance.RewardsSetSynchronizer.SelectLocalReward(reward));
        return new JsonObject { ["taking"] = index, ["type"] = reward.GetType().Name, ["ok"] = true };
    }

    public static JsonObject SkipRewards()
    {
        if (_rewardSet == null)
        {
            return Fail("no reward screen");
        }

        if (_cardScreen != null)
        {
            JsonObject result = SkipCard();
            if (result["ok"]?.GetValue<bool>() != true)
            {
                return result;
            }
        }

        int skipped = _rewardSet.Rewards.Count(reward => !reward.SuccessfullySelected);
        RewardsSetSynchronizer synchronizer = RunManager.Instance.RewardsSetSynchronizer;
        if (!synchronizer.IsRewardsSetCompleted(_rewardSet))
        {
            synchronizer.SkipLocalRewardsSet();
        }

        if (_rewardScreen != null)
        {
            NOverlayStack.Instance?.Remove(_rewardScreen);
        }

        _rewardSet = null;
        _rewardScreen = null;
        if (RunManager.Instance.DebugOnlyGetState() is { CurrentRoom: CombatRoom room } run
            && room.IsPreFinished && !CanProceedAct(run, room))
            SimProtocol.Track(RunManager.Instance.ProceedFromTerminalRewardsScreenAsync());
        return new JsonObject { ["skipped"] = skipped, ["ok"] = true };
    }

    public static JsonObject SkipCard()
    {
        if (_cardScreen is not { } screen || !Godot.GodotObject.IsInstanceValid(screen))
        {
            return Fail("no card reward screen");
        }

        // The game handles closing the overlay after its Skip alternative resolves.
        var alternatives = AccessTools.Field(typeof(NCardRewardSelectionScreen), "_extraOptions")?.GetValue(screen)
            as IReadOnlyList<CardRewardAlternative>;
        var cards = AccessTools.Field(typeof(NCardRewardSelectionScreen), "_options")?.GetValue(screen)
            as IReadOnlyList<CardCreationResult>;
        if (alternatives == null || cards == null)
        {
            return Fail("card reward options unavailable");
        }

        for (int i = 0; i < alternatives.Count; i++)
        {
            if (alternatives[i].OptionId == "Skip")
            {
                return CompleteCardChoice(screen, cards.Count + i)
                    ? new JsonObject { ["skipped"] = true, ["ok"] = true }
                    : Fail("card screen not awaiting a pick");
            }
        }

        return Fail("card reward cannot be skipped");
    }

    public static JsonObject TakeCard(int index)
    {
        if (_cardScreen == null || _cardSource == null)
        {
            return Fail("no card reward screen");
        }

        if (index < 0 || index >= _cardOptions.Count)
        {
            return Fail($"index out of range (0..{_cardOptions.Count - 1})");
        }

        string id = _cardOptions[index].Id.Entry;
        return CompleteCardChoice(_cardScreen, index)
            ? new JsonObject { ["took"] = id, ["index"] = index, ["ok"] = true }
            : Fail("card screen not awaiting a pick");
    }

    private static bool CompleteCardChoice(NCardRewardSelectionScreen screen, int index)
    {
        if (_cardSource?.GetValue(screen) is not TaskCompletionSource<int?> source || !source.TrySetResult(index))
        {
            return false;
        }

        return true;
    }

    // ---------------------------------------------------------------- map

    public static JsonObject ListMap(bool full = false)
    {
        RunState? run = RunManager.Instance?.DebugOnlyGetState();
        if (run == null)
        {
            return Fail("no run");
        }

        if (RunManager.Instance!.IsChangingRooms || _pendingVote != null)
        {
            return Fail("already changing rooms");
        }

        if (IsBooting(run))
        {
            return Fail("run still booting");
        }

        try
        {
            JsonObject result = new() { ["points"] = CaptureMapPoints(ReachableMapPoints(run)), ["ok"] = true };
            if (full)
            {
                IEnumerable<MapPoint> all = run.Map.GetAllMapPoints()
                    .Append(run.Map.StartingMapPoint).Append(run.Map.BossMapPoint);
                if (run.Map.SecondBossMapPoint is MapPoint secondBoss)
                {
                    all = all.Append(secondBoss);
                }

                result["allPoints"] = CaptureMapPoints(all.DistinctBy(point => point.coord), includeChildren: true);
            }

            return result;
        }
        catch (Exception ex)
        {
            return Fail(ex.GetType().Name + ": " + ex.Message);
        }
    }

    private static JsonArray CaptureMapPoints(IEnumerable<MapPoint> pool, bool includeChildren = false)
    {
        JsonArray points = new();
        foreach (MapPoint point in pool.OrderBy(p => p.coord.row).ThenBy(p => p.coord.col))
        {
            JsonObject item = new() { ["col"] = point.coord.col, ["row"] = point.coord.row, ["type"] = point.PointType.ToString() };
            if (includeChildren)
            {
                JsonArray children = new();
                foreach (MapPoint child in point.Children.OrderBy(p => p.coord.row).ThenBy(p => p.coord.col))
                {
                    children.Add(new JsonObject { ["col"] = child.coord.col, ["row"] = child.coord.row });
                }

                item["children"] = children;
            }

            points.Add(item);
        }

        return points;
    }

    public static JsonObject GoTo(int col, int row)
    {
        RunState? run = RunManager.Instance?.DebugOnlyGetState();
        if (run == null)
        {
            return Fail("no run");
        }

        if (RunManager.Instance!.IsChangingRooms || _pendingVote != null)
        {
            return Fail("already changing rooms");
        }

        if (RunManager.Instance.IsGameOver || RunManager.Instance.HasRunEnded)
        {
            return Fail("run is over");
        }

        if (IsBooting(run))
        {
            return Fail("run still booting");
        }

        MapPoint? target = ReachableMapPoints(run).FirstOrDefault(point => point.coord.col == col && point.coord.row == row);
        if (target == null) return Fail($"map point {col},{row} is not reachable");

        try
        {
            _pendingVote = target.coord;
            AbstractRoom? previousRoom = run.CurrentRoom;
            if (run.CurrentMapCoord != null || target.coord == run.Map.StartingMapPoint?.coord)
                SimProtocol.Track(ValidateMapTravel(RunManager.Instance.EnterMapCoord(target.coord), run, target, previousRoom, null));
            else
            {
                RoomType type = target.PointType == MapPointType.Unknown ? RollUnknownRoomType(run) : RoomFor(target.PointType);
                SimProtocol.Track(ValidateMapTravel(RunManager.Instance.EnterMapCoordDebug(
                    target.coord, type, target.PointType, showTransition: false), run, target, previousRoom, type));
            }
            return new JsonObject { ["moving"] = $"{col},{row}", ["type"] = target.PointType.ToString(), ["ok"] = true };
        }
        catch (Exception ex)
        {
            _pendingVote = null;
            return Fail(ex.GetType().Name + ": " + ex.Message);
        }
    }

    private static async Task ValidateMapTravel(Task travel, RunState run, MapPoint target, AbstractRoom? previousRoom, RoomType? expected)
    {
        try
        {
            await travel;
            expected ??= target.PointType is MapPointType.Unknown or MapPointType.Unassigned ? null : RoomFor(target.PointType);
            if (!ReferenceEquals(run, RunManager.Instance.DebugOnlyGetState())
                || run.CurrentMapCoord != target.coord || run.CurrentRoom is not { } room
                || ReferenceEquals(room, previousRoom) || expected.HasValue && room.RoomType != expected)
                throw new InvalidOperationException($"Map travel did not enter the expected room at {target.coord}");
        }
        finally
        {
            if (ReferenceEquals(run, RunManager.Instance.DebugOnlyGetState()) && _pendingVote == target.coord)
                _pendingVote = null;
        }
    }

    private static RoomType RollUnknownRoomType(RunState run)
    {
        HashSet<RoomType> blacklist = RunManager.BuildRoomTypeBlacklist(run.CurrentMapPointHistoryEntry, (IReadOnlyCollection<MapPoint>)(run.CurrentMapPoint?.Children ?? new HashSet<MapPoint>()));
        System.Reflection.MethodInfo? roll = AccessTools.Method(typeof(RunManager), "RollRoomTypeFor", new[] { typeof(MapPointType), typeof(IEnumerable<RoomType>) });
        return roll?.Invoke(RunManager.Instance, new object[] { MapPointType.Unknown, blacklist }) is RoomType room ? room : RoomType.Monster;
    }

    private static RoomType RoomFor(MapPointType point)
    {
        return point switch
        {
            MapPointType.Monster => RoomType.Monster,
            MapPointType.Elite => RoomType.Elite,
            MapPointType.Boss => RoomType.Boss,
            MapPointType.Treasure => RoomType.Treasure,
            MapPointType.Shop => RoomType.Shop,
            MapPointType.RestSite => RoomType.RestSite,
            MapPointType.Ancient => RoomType.Event,
            _ => RoomType.Monster,
        };
    }

    // ---------------------------------------------------------------- events

    public static JsonObject ListEvent()
    {
        if (CurrentRoom() is not EventRoom room)
        {
            return Fail("not in an event room");
        }

        EventModel? model = room.LocalMutableEvent;
        if (model == null)
        {
            return Fail("event model unavailable");
        }

        JsonArray options = new();
        IReadOnlyList<EventOption> list = model.CurrentOptions;
        for (int i = 0; i < list.Count; i++)
        {
            options.Add(new JsonObject
            {
                ["index"] = i,
                ["text"] = SafeText(list[i]),
                ["key"] = list[i].TextKey,
                ["description"] = SafeLocText(list[i].Description),
                ["locked"] = list[i].IsLocked,
                ["proceed"] = list[i].IsProceed,
            });
        }

        return new JsonObject { ["event"] = model.Id.ToString(), ["options"] = options, ["ok"] = true };
    }

    private static string SafeText(EventOption option)
    {
        try
        {
            return option.Title?.GetFormattedText() ?? option.TextKey;
        }
        catch
        {
            return option.TextKey;
        }
    }

    public static JsonObject ChooseEvent(int index)
    {
        if (CurrentRoom() is not EventRoom room)
        {
            return Fail("not in an event room");
        }

        EventModel? model = room.LocalMutableEvent;
        if (model == null)
        {
            return Fail("event model unavailable");
        }

        IReadOnlyList<EventOption> options = model.CurrentOptions;
        if (index < 0 || index >= options.Count)
        {
            return Fail($"index out of range (0..{options.Count - 1})");
        }

        EventOption option = options[index];
        if (option.IsLocked)
        {
            return Fail($"option {index} is locked");
        }

        try
        {
            // Continuation pages resolve through the option itself, everything else through the
            // synchroniser (mirrors NEventRoom.OptionButtonClicked).
            if (option.IsProceed)
            {
                SimProtocol.Track(option.Chosen());
                return new JsonObject { ["proceeded"] = index, ["ok"] = true };
            }

            var synchronizer = RunManager.Instance!.EventSynchronizer;
            synchronizer.ChooseLocalOption(index);
            // Native event clicks return after submitting the choice. The event task may
            // remain pending while its choice screen is open, so let SimProtocol expose it.
            return new JsonObject { ["chose"] = index, ["ok"] = true };
        }
        catch (Exception ex)
        {
            return Fail(ex.GetType().Name + ": " + ex.Message);
        }
    }

    // ---------------------------------------------------------------- rest site

    public static JsonObject ListRest()
    {
        if (CurrentRoom() is not RestSiteRoom room)
        {
            return Fail("not at a rest site");
        }

        JsonArray options = new();
        IReadOnlyList<RestSiteOption> list = room.Options;
        for (int i = 0; i < list.Count; i++)
        {
            options.Add(new JsonObject
            {
                ["index"] = i,
                ["id"] = list[i].OptionId,
                ["enabled"] = list[i].IsEnabled,
                ["title"] = SafeLocText(list[i].Title),
                ["description"] = SafeLocText(list[i].Description),
            });
        }

        return new JsonObject { ["options"] = options, ["ok"] = true };
    }

    public static JsonObject ChooseRestNow(int index)
    {
        if (CurrentRoom() is not RestSiteRoom room)
        {
            return Fail("not at a rest site");
        }

        RestSiteOption[] options = room.Options.ToArray();
        if (index < 0 || index >= options.Length)
        {
            return Fail($"index out of range (0..{options.Length - 1})");
        }

        if (!options[index].IsEnabled)
        {
            return Fail($"option {index} is disabled");
        }

        RestSiteOption selected = options[index];
        try
        {
            RestSiteSynchronizer? synchronizer = AccessTools.Field(typeof(RestSiteRoom), "_synchronizer")
                ?.GetValue(room) as RestSiteSynchronizer;
            if (synchronizer == null)
            {
                SimProtocol.Track(options[index].OnSelect());
            }
            else
            {
                SimProtocol.Track(synchronizer.ChooseLocalOption(index));
            }

            return new JsonObject { ["chose"] = index, ["id"] = selected.OptionId, ["ok"] = true };
        }
        catch (Exception ex)
        {
            return Fail(ex.GetType().Name + ": " + ex.Message);
        }
    }

    // ---------------------------------------------------------------- act

    private static (int act, AbstractRoom room)? _actTransition;
    private static Task? _actTask;
    private static Task? _combatEndTask;
    private static Task? _rewardPresentationTask;
    private static void TrackCombatEnd(Task __result)
    {
        _combatEndTask = __result;
        SimProtocol.TrackTransition(__result);
    }

    private static void TrackRewardPresentation(Task __result)
    {
        _rewardPresentationTask = __result;
        SimProtocol.TrackTransition(__result);
    }
    private static void TrackActTransition(Task __result)
    {
        if (_actTransition != null || SimHost.NativeOwnsWrites)
        {
            if (RunManager.Instance.DebugOnlyGetState() is { CurrentRoom: { } room } run)
                _actTransition ??= (run.CurrentActIndex, room);
            _actTask = __result;
            SimProtocol.TrackTransition(__result);
        }
    }

    internal static void ResetRunTracking()
    {
        _rewardSet = null;
        _rewardScreen = null;
        _cardScreen = null;
        _cardOptions.Clear();
        _genericScreen = null;
        _handSelection = null;
        _genericCards = _genericSource = _cardSource = null;
        _lastSweep = default;
        _pendingVote = null;
        _leftShop = null;
        _actTransition = null;
        _actTask = _combatEndTask = _rewardPresentationTask = _treasureOpening = null;
        _treasureNode = null;
        _treasureSkipped = false;
        ObserveOverlayStack(null);
        SimNativeInput.Reset();
    }

    internal static bool Transitioning => _pendingVote != null || _actTransition != null
        || _combatEndTask is { IsCompleted: false } || _rewardPresentationTask is { IsCompleted: false }
        || TreasureTransitioning
        || RunManager.Instance.IsChangingRooms;

    private static bool SecondBossPending(RunState run) =>
        run.CurrentMapCoord == run.Map.BossMapPoint.coord
        && run.Map.SecondBossMapPoint is { } second
        && !SimHost.HasDefeatedBoss(run, second.coord);

    private static bool CanProceedAct(RunState run, CombatRoom room) =>
        room.IsPreFinished && room.RoomType == RoomType.Boss && !SecondBossPending(run)
        && (run.CurrentMapPoint == (run.Map.SecondBossMapPoint ?? run.Map.BossMapPoint)
            || (!SimHost.Strict && run.CurrentMapCoord == null));

    private static IEnumerable<MapPoint> ReachableMapPoints(RunState run)
    {
        if (run.CurrentMapPoint is { } here)
            return here.Children.Where(point => !run.VisitedMapCoords.Contains(point.coord));

        if (run.Map.StartingMapPoint is { } start && !run.VisitedMapCoords.Contains(start.coord)
            && (run.CurrentActIndex > 0 || run.CurrentRoom is MapRoom || start.PointType == MapPointType.Ancient))
            return new[] { start };

        int firstRow = run.Map.GetAllMapPoints().Select(point => point.coord.row).DefaultIfEmpty(1).Min();
        return run.Map.GetPointsInRow(firstRow == 0 ? 1 : firstRow);
    }

    public static JsonObject ProceedAct(bool legacy = false)
    {
        if (RunManager.Instance.DebugOnlyGetState() is not { CurrentRoom: CombatRoom room } run
            || !(CanProceedAct(run, room) || legacy && room.IsPreFinished
                && room.RoomType == RoomType.Boss && !SecondBossPending(run)))
            return Fail("boss room is not ready to proceed");
        if (Transitioning) return Fail("act transition already running");

        _actTransition = (run.CurrentActIndex, room);
        _actTask = null;
        try
        {
            RunManager.Instance.ActChangeSynchronizer.SetLocalPlayerReady();
            return new JsonObject { ["proceeding"] = true, ["ok"] = true };
        }
        catch (Exception ex)
        {
            _actTransition = null;
            return Fail(ex.GetType().Name + ": " + ex.Message);
        }
    }

    // ---------------------------------------------------------------- shop

    private static MerchantInventory? ShopInventory()
    {
        try
        {
            return MegaCrit.Sts2.Core.Nodes.Rooms.NMerchantRoom.Instance?.Inventory?.Inventory;
        }
        catch
        {
            return null;
        }
    }

    internal static void NativeShopLeft()
    {
        if (SimHost.NativeOwnsWrites) _leftShop = CurrentRoom() as MerchantRoom;
    }

    internal static void NativeTreasureLeft()
    {
        if (SimHost.NativeOwnsWrites || SimHost.NativeFinishing) _treasureSkipped = true;
    }

    private static bool InShop() => CurrentRoom()?.RoomType == RoomType.Shop;

    public static JsonObject LeaveShop()
    {
        if (CurrentRoom() is not MerchantRoom shop)
        {
            return Fail("not in a shop");
        }

        if (_genericScreen != null)
        {
            return Fail("finish card selection first");
        }

        _leftShop = shop;
        RunManager.Instance.Proceed();
        return new JsonObject { ["left"] = true, ["ok"] = true };
    }

    public static JsonObject ListShop()
    {
        if (!InShop())
        {
            return Fail("not in a shop");
        }

        MerchantInventory? inventory = ShopInventory();
        if (inventory == null)
        {
            return Fail("shop stock unavailable");
        }

        JsonArray entries = new();
        List<MerchantEntry> all = inventory.AllEntries;
        for (int i = 0; i < all.Count; i++)
        {
            MerchantEntry entry = all[i];
            JsonObject item = new()
            {
                ["index"] = i,
                ["kind"] = entry is MerchantCardEntry ? "card"
                    : entry is MerchantRelicEntry ? "relic"
                    : entry is MerchantPotionEntry ? "potion"
                    : entry is MerchantCardRemovalEntry ? "removal"
                    : "other",
                ["id"] = EntryId(entry),
                ["cost"] = entry.Cost,
                ["stocked"] = entry.IsStocked,
                ["affordable"] = entry.EnoughGold,
            };
            if (entry is MerchantCardEntry cardEntry && cardEntry.CreationResult?.Card is CardModel card)
            {
                item["upgrade"] = card.CurrentUpgradeLevel;
                item["type"] = card.Type.ToString();
                item["onSale"] = cardEntry.IsOnSale;
                if (card.Enchantment != null) item["enchantment"] = card.Enchantment.Id.Entry;
            }
            entries.Add(item);
        }

        return new JsonObject { ["entries"] = entries, ["gold"] = Me()?.Gold ?? 0, ["ok"] = true };
    }

    internal static string EntryId(MerchantEntry entry)
    {
        try
        {
            return entry switch
            {
                MerchantCardEntry card => card.CreationResult?.Card.Id.Entry ?? "",
                MerchantRelicEntry relic => relic.Model?.Id.Entry ?? "",
                MerchantPotionEntry potion => potion.Model?.Id.Entry ?? "",
                _ => entry.GetType().Name,
            };
        }
        catch
        {
            return entry.GetType().Name;
        }
    }

    public static JsonObject BuyShop(int index)
    {
        if (!InShop())
        {
            return Fail("not in a shop");
        }

        MerchantInventory? inventory = ShopInventory();
        if (inventory == null)
        {
            return Fail("shop stock unavailable");
        }

        List<MerchantEntry> entries = inventory.AllEntries;
        if (index < 0 || index >= entries.Count)
        {
            return Fail($"index out of range (0..{entries.Count - 1})");
        }

        MerchantEntry entry = entries[index];
        if (entry.IsStocked == false)
        {
            return Fail($"entry {index} already sold");
        }

        if (!entry.EnoughGold)
        {
            return Fail($"not enough gold (cost={entry.Cost}, gold={Me()?.Gold ?? 0})");
        }

        try
        {
            string id = EntryId(entry);
            SimProtocol.Track(RunManager.Instance.MerchantSynchronizer.PurchaseLocalEntry(entry));
            return new JsonObject { ["buying"] = id, ["index"] = index, ["cost"] = entry.Cost, ["ok"] = true };
        }
        catch (Exception ex)
        {
            return Fail(ex.GetType().Name + ": " + ex.Message);
        }
    }

    public static JsonObject RemoveShop() => ListShop();

    // ---------------------------------------------------------------- treasure

    /// <summary>The chest button disables itself on open; that flag is the only "already looted" signal.</summary>
    private static bool ChestOpened()
    {
        try
        {
            MegaCrit.Sts2.Core.Nodes.Rooms.NTreasureRoom? room = MegaCrit.Sts2.Core.Nodes.NRun.Instance?.TreasureRoom;
            object? button = room == null ? null : AccessTools.Field(room.GetType(), "_chestButton")?.GetValue(room);
            if (button == null)
            {
                return false;
            }

            System.Reflection.FieldInfo? enabled = AccessTools.Field(button.GetType(), "_isEnabled")
                                                   ?? AccessTools.Field(typeof(MegaCrit.Sts2.Core.Nodes.GodotExtensions.NClickableControl), "_isEnabled");
            return enabled?.GetValue(button) is false;
        }
        catch
        {
            return false;
        }
    }

    public static JsonObject OpenTreasure()
    {
        if (CurrentRoom() is not TreasureRoom)
        {
            return Fail("not in a treasure room");
        }

        try
        {
            MegaCrit.Sts2.Core.Nodes.Rooms.NTreasureRoom? room = MegaCrit.Sts2.Core.Nodes.NRun.Instance?.TreasureRoom;
            if (room == null)
            {
                return Fail("treasure room not on screen");
            }

            if (ChestOpened())
            {
                return Fail("chest already open");
            }

            System.Reflection.MethodInfo? open = AccessTools.Method(typeof(MegaCrit.Sts2.Core.Nodes.Rooms.NTreasureRoom), "OnChestButtonReleased");
            if (open == null)
            {
                return Fail("chest button handler missing");
            }

            open.Invoke(room, new object?[] { null });
            return new JsonObject { ["opened"] = true, ["ok"] = true };
        }
        catch (Exception ex)
        {
            return Fail(ex.GetType().Name + ": " + ex.Message);
        }
    }

    // ---------------------------------------------------------------- shared

    private static AbstractRoom? CurrentRoom()
    {
        try
        {
            return RunManager.Instance?.DebugOnlyGetState()?.CurrentRoom;
        }
        catch
        {
            return null;
        }
    }

    internal static bool IsBooting(RunState? run) =>
        run != null && run.CurrentRoom == null && CombatManager.Instance?.IsInProgress != true
        && RunManager.Instance is { IsChangingRooms: false, IsGameOver: false, HasRunEnded: false };

    private static Player? Me()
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

    /// <summary>What the run is waiting for; the only state a client should branch on.</summary>
    public static string Awaiting(bool protocol = false)
    {
        RunManager? manager = RunManager.Instance;
        if (Transitioning)
        {
            return "moving";
        }

        try
        {
            if (manager?.IsGameOver == true || manager?.HasRunEnded == true)
            {
                return "gameover";
            }

            if (IsBooting(manager?.DebugOnlyGetState()))
            {
                return "booting";
            }

        }
        catch
        {
            // run not ready
        }

        if (SelectionToken != null)
        {
            return "select";
        }

        if (CardChoicePending)
        {
            return "card";
        }

        if (ScreenAvailable(_rewardScreen))
        {
            if (_cardOptions.Count > 0 || _rewardSet == null || _rewardSet.Rewards.Any(r => !r.SuccessfullySelected))
            {
                return "reward";
            }
        }

        AbstractRoom? room = CurrentRoom();
        bool inCombat = false;
        try
        {
            inCombat = CombatManager.Instance?.IsInProgress == true;
        }
        catch
        {
            inCombat = false;
        }

        switch (room)
        {
            case RestSiteRoom rest:
                return rest.Options.Any(o => o.IsEnabled) ? "rest" : "map";
            case MerchantRoom shop:
                return shop != _leftShop && ShopInventory()?.AllEntries.Any(e => e.IsStocked) == true ? "shop" : "map";
            case TreasureRoom:
                if (protocol && TreasureOffers != null) return "reward";
                return _treasureSkipped || ChestOpened() ? "map" : "treasure";
            case EventRoom eventRoom:
                if (protocol && eventRoom.LocalMutableEvent?.IsFinished == true && NMapScreen.Instance?.IsOpen != true)
                    return "event";

                try
                {
                    EventModel? model = eventRoom.LocalMutableEvent;
                    if (model != null && !model.IsFinished)
                    {
                        return model.CurrentOptions.Count > 0 ? "event" : protocol ? "moving" : "map";
                    }

                    return "map";
                }
                catch
                {
                    return "event";
                }

            case CombatRoom finished:
                if (inCombat)
                {
                    return "none";
                }

                // A beaten act boss still needs the act transition, not a plain map hop.
                return manager?.DebugOnlyGetState() is { } run && CanProceedAct(run, finished) ? "act" : "map";
            case null:
                return inCombat ? "none" : "map";
        }

        return "map";
    }

    /// <summary>Housekeeping called once per frame from the pump.</summary>
    public static void Tick()
    {
        if (_pendingVote is MapCoord pending && RunManager.Instance?.IsChangingRooms != true)
        {
            _pendingVote = null;
            if (pending == default)
            {
                Log.Warn("[ninefold] cleared empty vote", 0);
            }
        }

        if (_leftShop != null && CurrentRoom() != _leftShop)
        {
            _leftShop = null;
        }

        if (_actTransition is { } transition && RunManager.Instance is { IsChangingRooms: false } manager
            && (_actTask is { IsCompleted: true } || manager.HasRunEnded
                || (_actTask == null && (manager.DebugOnlyGetState() is not { } run
                    || run.CurrentActIndex != transition.act || run.CurrentRoom != transition.room))))
            _actTransition = null;

        if (!SimHost.Strict && !SimHost.NativeOwnsWrites && !SimHost.NativeFinishing) SweepModals();
    }

    /// <summary>Headless never dismisses tutorial modals, so sweep leftovers twice a second.</summary>
    private static void SweepModals()
    {
        if ((DateTime.UtcNow - _lastSweep).TotalMilliseconds < 500)
        {
            return;
        }

        _lastSweep = DateTime.UtcNow;
        try
        {
            MegaCrit.Sts2.Core.Nodes.CommonUi.NModalContainer? container =
                MegaCrit.Sts2.Core.Nodes.CommonUi.NModalContainer.Instance;
            if (container?.OpenModal is MegaCrit.Sts2.Core.Nodes.Ftue.NFtue)
            {
                container.Clear();
            }
        }
        catch
        {
            // container not ready
        }
    }

    // ---------------------------------------------------------------- potions

    public static JsonObject ListPotions()
    {
        Player? player = Me();
        if (player == null)
        {
            return Fail("no player");
        }

        JsonArray slots = new();
        IReadOnlyList<PotionModel?> all = player.PotionSlots;
        for (int i = 0; i < all.Count; i++)
        {
            PotionModel? potion = all[i];
            slots.Add(potion == null
                ? new JsonObject { ["slot"] = i, ["empty"] = true }
                : new JsonObject
                {
                    ["slot"] = i,
                    ["id"] = potion.Id.Entry,
                    ["targeted"] = potion.TargetType.ToString(),
                });
        }

        return new JsonObject { ["slots"] = slots, ["max"] = player.MaxPotionCount, ["ok"] = true };
    }

    public static JsonObject UsePotion(int slot, int? targetIndex)
    {
        Player? player = Me();
        if (player == null)
        {
            return Fail("no player");
        }

        IReadOnlyList<PotionModel?> slots = player.PotionSlots;
        if (slot < 0 || slot >= slots.Count || slots[slot] == null)
        {
            return Fail($"empty or invalid slot {slot}");
        }

        PotionModel potion = slots[slot]!;
        ActionExecutor? executor = RunManager.Instance?.ActionExecutor;
        if (executor != null && (executor.IsRunning || executor.CurrentlyRunningAction != null)) return Fail("action queue busy");

        Creature? target = null;
        if (potion.TargetType is TargetType.AnyEnemy or TargetType.AnyAlly)
        {
            IReadOnlyList<Creature> enemies = potion.TargetType == TargetType.AnyEnemy
                ? CombatManager.Instance?.DebugOnlyGetState()?.HittableEnemies ?? Array.Empty<Creature>()
                : CombatManager.Instance?.DebugOnlyGetState()?.Allies.Where(a => a.IsAlive).ToList() ?? new List<Creature>();
            if (targetIndex is not int wanted)
            {
                return Fail("this potion needs a target");
            }

            if (wanted < 0 || wanted >= enemies.Count)
            {
                return Fail($"target out of range (0..{enemies.Count - 1})");
            }

            target = enemies[wanted];
        }

        try
        {
            potion.EnqueueManualUse(target);
            return new JsonObject { ["used"] = potion.Id.Entry, ["slot"] = slot, ["ok"] = true };
        }
        catch (Exception ex)
        {
            return Fail(ex.GetType().Name + ": " + ex.Message);
        }
    }

    public static JsonObject DropPotion(int slot)
    {
        Player? player = Me();
        if (player == null)
        {
            return Fail("no player");
        }

        IReadOnlyList<PotionModel?> slots = player.PotionSlots;
        if (slot < 0 || slot >= slots.Count || slots[slot] == null)
        {
            return Fail($"empty or invalid slot {slot}");
        }

        PotionModel potion = slots[slot]!;
        try
        {
            TaskHelper.RunSafely(MegaCrit.Sts2.Core.Commands.PotionCmd.Discard(potion));
            return new JsonObject { ["dropped"] = potion.Id.Entry, ["slot"] = slot, ["ok"] = true };
        }
        catch (Exception ex)
        {
            return Fail(ex.GetType().Name + ": " + ex.Message);
        }
    }

    private static JsonObject Fail(string message)
    {
        return new JsonObject { ["ok"] = false, ["error"] = message };
    }
}
