using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.Json.Nodes;
using Godot;
using HarmonyLib;
using MegaCrit.Sts2.Core.Entities.CardRewardAlternatives;
using MegaCrit.Sts2.Core.Entities.Cards;
using MegaCrit.Sts2.Core.Events;
using MegaCrit.Sts2.Core.Models;
using MegaCrit.Sts2.Core.Nodes;
using MegaCrit.Sts2.Core.Nodes.Cards;
using MegaCrit.Sts2.Core.Nodes.Cards.Holders;
using MegaCrit.Sts2.Core.Nodes.Combat;
using MegaCrit.Sts2.Core.Nodes.Events;
using MegaCrit.Sts2.Core.Nodes.GodotExtensions;
using MegaCrit.Sts2.Core.Nodes.RestSite;
using MegaCrit.Sts2.Core.Nodes.Rewards;
using MegaCrit.Sts2.Core.Nodes.Rooms;
using MegaCrit.Sts2.Core.Nodes.Screens;
using MegaCrit.Sts2.Core.Nodes.Screens.CardSelection;
using MegaCrit.Sts2.Core.Nodes.Screens.Overlays;
using MegaCrit.Sts2.Core.Nodes.Screens.Shops;
using MegaCrit.Sts2.Core.Nodes.Screens.TreasureRoomRelic;
using MegaCrit.Sts2.Core.Rooms;

namespace Ninefold.Sim;

internal sealed class SimUiLocator
{
    internal readonly List<(Control Node, bool IsTarget)> Targets = new();

    internal static bool IsLive(Control? node, Viewport viewport) => node != null
        && GodotObject.IsInstanceValid(node) && node.IsInsideTree() && node.IsVisibleInTree()
        && !node.IsQueuedForDeletion() && node.GetViewport() == viewport;

    private static object? Field(Control node, string name) =>
        AccessTools.Field(node.GetType(), name)?.GetValue(node);

    private static IEnumerable<T> Descendants<T>(Node root) where T : Control
    {
        foreach (Node child in root.GetChildren())
        {
            if (!GodotObject.IsInstanceValid(child) || child.IsQueuedForDeletion()) continue;
            if (child is T match) yield return match;
            foreach (T nested in Descendants<T>(child)) yield return nested;
        }
    }

    private static T? Item<T>(IReadOnlyList<T>? items, int index) where T : class? =>
        items != null && index >= 0 && index < items.Count ? items[index] : null;

    internal void Resolve(JsonObject preview, Viewport viewport)
    {
        Targets.Clear();
        bool Live(Control? node) => IsLive(node, viewport);
        void Add(Control? node, bool isTarget = false)
        {
            if (Live(node)) Targets.Add((node!, isTarget));
        }

        string? kind = SimHost.Text(preview, "kind");
        if (kind == "select")
        {
            ResolveSelection(preview, viewport);
            return;
        }
        if (preview["params"] is not JsonObject args) return;
        string? id = SimHost.Text(args, "id");
        int index = SimHost.Number<int>(args, "index") ?? -1;
        var run = SimHost.Run;
        var player = run?.Players.FirstOrDefault();
        var room = NCombatRoom.Instance;
        var nativeRun = NRun.Instance;
        var top = NOverlayStack.Instance?.Peek();
        switch (kind)
        {
            case "play_card":
                string? cardId = SimHost.Text(args, "cardInstanceId");
                var card = player?.PlayerCombatState?.Hand.Cards.FirstOrDefault(c => SimState.MatchesCardHandle(c, cardId));
                if (card != null && Live(room) && room!.Ui?.Hand is { } hand && Live(hand))
                    Add(hand.ActiveHolders.FirstOrDefault(h => Live(h) && ReferenceEquals(h.CardModel, card))?.Hitbox);
                break;
            case "use_potion":
            case "drop_potion":
                int slot = SimHost.Number<int>(args, "slot") ?? -1;
                var potion = Item(player?.PotionSlots, slot);
                var holder = Live(nativeRun) ? Item(nativeRun!.GlobalUi?.TopBar?.PotionContainer?.Holders, slot) : null;
                if (potion != null && potion.Id.Entry == SimHost.Text(args, "potionId") && Live(holder)
                    && holder!.Potion is { } node && Live(node) && ReferenceEquals(node.Model, potion))
                    Add(holder);
                break;
            case "end_turn":
                if (Live(room) && player?.PlayerCombatState is { } combat
                    && combat.TurnNumber == SimHost.Number<int>(args, "turn"))
                    Add(room!.Ui?.EndTurnButton);
                break;
            case "reward_take" when Live(nativeRun?.TreasureRoom) && SimHost.Text(preview, "handle")?.StartsWith("reward_take:treasure:", StringComparison.Ordinal) == true:
                var relic = Item(SimFlows.PreviewTreasureOffers, index);
                var collection = Field(nativeRun!.TreasureRoom!, "_relicCollection") as NTreasureRoomRelicCollection;
                if (relic != null && relic.Id.Entry == SimHost.Text(args, "relic") && Live(collection))
                    Add(collection!.HoldersInUse.FirstOrDefault(h => Live(h) && Live(h.Relic)
                        && ReferenceEquals(h.Relic.Model, relic)));
                break;
            case "reward_take" when top is NRewardsScreen rewards && Live(rewards):
                var reward = Item(SimFlows.PreviewRewards, index);
                if (reward != null && reward.GetType().Name == SimHost.Text(args, "type"))
                    Add(Descendants<NRewardButton>(rewards).FirstOrDefault(b => Live(b) && ReferenceEquals(b.Reward, reward)));
                break;
            case "reward_skip" when top is NRewardsScreen screen && Live(screen):
                Add(Field(screen, "_proceedButton") as Control);
                break;
            case "card_take" when top is NCardRewardSelectionScreen cards && Live(cards):
                var option = Item(Field(cards, "_options") as IReadOnlyList<CardCreationResult>, index);
                if (option?.Card is { } offered && SimState.MatchesCardHandle(offered, SimHost.Text(args, "cardInstanceId")))
                    Add(Descendants<NCardHolder>(cards).FirstOrDefault(h => Live(h) && ReferenceEquals(h.CardModel, offered))?.Hitbox);
                break;
            case "card_alternative" when top is NCardRewardSelectionScreen alternatives && Live(alternatives):
                var alternative = Item(Field(alternatives, "_extraOptions") as IReadOnlyList<CardRewardAlternative>, index);
                if (alternative != null && alternative.OptionId == id
                    && Field(alternatives, "_rewardAlternativesContainer") is Control container && Live(container))
                {
                    var button = Descendants<NCardRewardAlternativeButton>(container)
                        .Where(b => !b.IsQueuedForDeletion()).ElementAtOrDefault(index);
                    if (Live(button) && Field(button!, "_optionName") as string == alternative.Title.GetFormattedText())
                        Add(button);
                }
                break;
            case "shop_buy" when nativeRun?.MerchantRoom is { } shop && Live(shop) && Live(shop.Inventory):
                var entry = Item(shop.Inventory.Inventory?.AllEntries, index);
                if (entry != null && entry.IsStocked && SimFlows.EntryId(entry) == id)
                    Add(shop.Inventory.IsOpen
                        ? Descendants<NMerchantSlot>(shop.Inventory).FirstOrDefault(s => Live(s) && ReferenceEquals(s.Entry, entry))?.Hitbox
                        : shop.MerchantButton);
                break;
            case "shop_leave" when nativeRun?.MerchantRoom is { } merchant && Live(merchant):
                Add(Live(merchant.Inventory) && merchant.Inventory.IsOpen
                    ? Field(merchant.Inventory, "_backButton") as Control : merchant.ProceedButton);
                break;
            case "event_choose" when nativeRun?.EventRoom is { } eventRoom && Live(eventRoom)
                && eventRoom.Layout is { } layout && Live(layout)
                && run?.CurrentRoom is EventRoom { LocalMutableEvent: { } model }:
                var eventOption = Item(model.CurrentOptions, index);
                if (model.IsFinished && id == "PROCEED")
                    Add(layout.OptionButtons.FirstOrDefault(b => Live(b) && b.Option?.IsProceed == true));
                else if (eventOption != null && eventOption.TextKey == id)
                {
                    var button = layout.OptionButtons.FirstOrDefault(b => Live(b) && ReferenceEquals(b.Option, eventOption));
                    if (button == null && layout is NAncientEventLayout
                        && Field(layout, "_dialogueHitbox") is NClickableControl { IsEnabled: true } dialogue)
                        Add(dialogue);
                    else Add(button);
                }
                break;
            case "rest_choose" when nativeRun?.RestSiteRoom is { } rest && Live(rest)
                && run?.CurrentRoom is RestSiteRoom restModel:
                var restOption = Item(restModel.Options, index);
                if (restOption != null && restOption.OptionId == id)
                    Add(Descendants<NRestSiteButton>(rest).FirstOrDefault(b => Live(b) && ReferenceEquals(b.Option, restOption)));
                break;
            case "treasure_open" when nativeRun?.TreasureRoom is { } treasure && Live(treasure)
                && run?.CurrentRoom is TreasureRoom:
                Add(Field(treasure, "_chestButton") as Control);
                break;
        }

        if ((kind is "play_card" or "use_potion") && Targets.Count > 0 && Live(room)
            && SimHost.Text(args, "targetHandle") is { } target)
        {
            var creature = room!.CreatureNodes.FirstOrDefault(c => Live(c) && c.Entity is { IsAlive: true } entity
                && SimState.CreatureHandle(entity) == target);
            Add(creature?.Hitbox, isTarget: true);
        }
    }

    private void ResolveSelection(JsonObject preview, Viewport viewport)
    {
        if (!SimProtocol.MatchesSelection(SimHost.Text(preview, "selectionId"))
            || SimFlows.PreviewSelectionScreen is not Control screen || !IsLive(screen, viewport)) return;
        bool cancel = SimHost.Text(preview, "mode") == "cancel";
        var indices = preview["indices"] as JsonArray;
        if (cancel || indices is { Count: 0 })
        {
            string[] fields = screen switch
            {
                NPlayerHand => new[] { "_selectModeConfirmButton" },
                NChooseACardSelectionScreen or NChooseABundleSelectionScreen => new[] { "_skipButton" },
                _ when cancel => new[] { "_previewCancelButton", "_singlePreviewCancelButton", "_multiPreviewCancelButton", "_closeButton" },
                _ => new[] { "_confirmButton" },
            };
            var button = fields.Select(name => Field(screen, name) as Control).FirstOrDefault(b => IsLive(b, viewport));
            if (button != null) Targets.Add((button, false));
            return;
        }
        if (SimHost.Text(preview, "mode") != "take" || indices is not { Count: <= 16 }) return;

        var bundles = screen is NChooseABundleSelectionScreen ? SimFlows.PreviewBundles : null;
        var cards = bundles == null ? SimFlows.PreviewSelectionCards : null;
        foreach (JsonNode? value in indices)
        {
            if (value is not JsonValue scalar || !scalar.TryGetValue(out int index)) continue;
            Control? hitbox = null;
            if (Item(bundles, index) is { } bundle)
                hitbox = Descendants<NCardBundle>(screen).FirstOrDefault(b => IsLive(b, viewport)
                    && ReferenceEquals(b.Bundle, bundle))?.Hitbox;
            else if (Item(cards, index) is { } card)
                hitbox = Descendants<NCardHolder>(screen).FirstOrDefault(h => IsLive(h, viewport)
                    && ReferenceEquals(h.CardModel, card))?.Hitbox;
            if (hitbox != null && IsLive(hitbox, viewport)) Targets.Add((hitbox, false));
        }
    }
}
