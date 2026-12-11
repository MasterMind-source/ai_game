using System;
using System.Collections.Generic;
using System.Threading.Tasks;
using HarmonyLib;
using MegaCrit.Sts2.Core.Events;
using MegaCrit.Sts2.Core.Nodes.CommonUi;
using MegaCrit.Sts2.Core.Multiplayer.Game;
using MegaCrit.Sts2.Core.Nodes.Combat;
using MegaCrit.Sts2.Core.Nodes.Events.Custom;
using MegaCrit.Sts2.Core.Nodes.Events.Custom.CrystalSphere;
using MegaCrit.Sts2.Core.Nodes.Potions;
using MegaCrit.Sts2.Core.Nodes.RestSite;
using MegaCrit.Sts2.Core.Nodes.Rewards;
using MegaCrit.Sts2.Core.Nodes.Rooms;
using MegaCrit.Sts2.Core.Nodes.Screens;
using MegaCrit.Sts2.Core.Nodes.Screens.CardSelection;
using MegaCrit.Sts2.Core.Nodes.Screens.Map;
using MegaCrit.Sts2.Core.Nodes.Screens.PauseMenu;
using MegaCrit.Sts2.Core.Nodes.Screens.Shops;
using MegaCrit.Sts2.Core.Nodes.Screens.TreasureRoomRelic;
using MegaCrit.Sts2.Core.Rooms;
using MegaCrit.Sts2.Core.Runs;

namespace Ninefold.Sim;

// Gate native UI callbacks, leaving engine continuations and read-only browsing alone.
internal static class SimNativeInput
{
    private static readonly List<Task> Pending = new();
    internal static bool LegacyRpc { get; set; }
    internal static bool Busy
    {
        get
        {
            Pending.RemoveAll(task => task.IsCompleted);
            return Pending.Count != 0;
        }
    }

    internal static void Reset()
    {
        LegacyRpc = false;
        Pending.Clear();
    }

    internal static void Patch(Harmony harmony)
    {
        void Gate<T>(string method, string prefix = nameof(AllowWrite), Type[]? signature = null) =>
            harmony.Patch(AccessTools.Method(typeof(T), method, signature), prefix: Hook(prefix));
        void Track<T>(string method) =>
            harmony.Patch(AccessTools.Method(typeof(T), method), postfix: Hook(nameof(TrackNative)));
        void Guard<T>(params string[] methods)
        {
            foreach (string method in methods) Gate<T>(method);
        }
        void Selection<T>(params string[] methods)
        {
            foreach (string method in methods) Gate<T>(method, nameof(AllowSelection));
        }

        Gate<NPlayerHand>("StartCardPlay");
        Selection<NPlayerHand>("SelectCardInSimpleMode", "SelectCardInUpgradeMode", "OnSelectModeConfirmButtonPressed");
        Guard<NEndTurnButton>("OnPress", "OnRelease", nameof(NEndTurnButton.CallReleaseLogic),
            nameof(NEndTurnButton.SecretEndTurnLogicViaFtue));
        Guard<NPotionPopup>("OnUseButtonPressed", "OnDiscardButtonPressed");
        Gate<NPotionHolder>(nameof(NPotionHolder.UsePotion), nameof(AllowTask));
        Gate<NMapScreen>(nameof(NMapScreen.OnMapPointSelectedLocally));
        Gate<NMerchantSlot>("OnSelected", nameof(AllowTask));
        Gate<NMerchantRoom>("OnProceedButtonReleased");
        harmony.Patch(AccessTools.Method(typeof(RunManager), nameof(RunManager.Proceed)),
            postfix: new HarmonyMethod(AccessTools.Method(typeof(SimFlows), nameof(SimFlows.NativeShopLeft))));
        Gate<NEventRoom>(nameof(NEventRoom.OptionButtonClicked));
        Guard<NRestSiteButton>("OnRelease");
        Gate<NRestSiteRoom>("OnProceedButtonReleased");
        Guard<NTreasureRoom>("OnChestButtonReleased");
        Gate<NTreasureRoom>("OnProceedButtonReleased", nameof(LeaveNativeTreasure));
        Gate<NTreasureRoomRelicCollection>("PickRelic", nameof(AllowSelection));
        Gate<NRewardsScreen>("OnProceedButtonPressed");
        Gate<NRewardButton>("OnRelease");
        Selection<NCardRewardSelectionScreen>("SelectCard", "OnAlternateRewardSelected");
        Selection<NChooseACardSelectionScreen>("SelectHolder", "OnSkipButtonReleased");
        Selection<NChooseABundleSelectionScreen>("OnBundleClicked", "ConfirmSelection", "OnSkipButtonReleased");
        Selection<NSimpleCardSelectScreen>("OnCardClicked", "CompleteSelection");
        Selection<NCombatPileCardSelectScreen>("OnCardClicked", "CompleteSelection");
        Selection<NDeckCardSelectScreen>("OnCardClicked", "CloseSelection", "ConfirmSelection");
        Selection<NDeckUpgradeSelectScreen>("OnCardClicked", "CloseSelection", "ConfirmSelection");
        Selection<NDeckTransformSelectScreen>("OnCardClicked", "CloseSelection", "CompleteSelection");
        Selection<NDeckEnchantSelectScreen>("OnCardClicked", "CloseSelection", "ConfirmSelection");
        Guard<NPauseMenu>("OnGiveUpButtonPressed", "OnDisconnectButtonPressed", "OnSaveAndQuitButtonPressed");
        Gate<NAbandonRunConfirmPopup>("OnYesButtonPressed", nameof(AllowSelection));
        harmony.Patch(AccessTools.PropertySetter(typeof(RunManager), nameof(RunManager.IsPaused)), prefix: Hook(nameof(AllowNativePause)));
        Guard<NCrystalSphereScreen>("OnCellReleased", "OnProceedButtonPressed");
        Gate<NFakeMerchant>("OnProceedButtonReleased");

        Track<NMerchantSlot>("OnSelected");
        Track<NPotionHolder>(nameof(NPotionHolder.UsePotion));
        Track<RewardsSetSynchronizer>("SelectLocalReward");
        Track<RunManager>(nameof(RunManager.ProceedFromTerminalRewardsScreenAsync));
        Track<NTreasureRoomRelicCollection>("AnimateRelicAwards");
        Track<EventSynchronizer>("ChooseOrFinish");
        Track<EventOption>(nameof(EventOption.Chosen));
        Track<RestSiteSynchronizer>("ChooseLocalOption");
        Track<NCrystalSphereScreen>("OnCellClicked");
        Track<NPauseMenu>("CloseToMenu");
    }

    private static HarmonyMethod Hook(string name) => new(AccessTools.Method(typeof(SimNativeInput), name));

    internal static bool AllowWrite() => !SimHost.Resetting && (SimHost.Phase is not ("starting" or "in_run" or "run_lost")
        || SimHost.LiveRun() != null && (SimHost.NativeOwnsWrites || SimProtocol.ExecutingAction || LegacyRpc)
        || SimHost.Phase == "starting" && LegacyRpc);

    private static bool AllowNativePause(bool value) => !value || AllowWrite();
    private static bool AllowSelection() => AllowWrite() || SimHost.NativeFinishing;
    private static bool AllowTask(ref Task __result)
    {
        if (AllowWrite()) return true;
        __result = Task.CompletedTask;
        return false;
    }

    private static bool LeaveNativeTreasure()
    {
        if (!AllowWrite() && !(SimHost.NativeFinishing && SimFlows.NativeTreasurePending)) return false;
        SimFlows.NativeTreasureLeft();
        return true;
    }

    private static void TrackNative(Task __result)
    {
        if (__result != null && (SimHost.NativeOwnsWrites || SimHost.NativeFinishing))
            Pending.Add(__result);
    }
}
