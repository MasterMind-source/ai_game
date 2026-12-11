using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.Json.Nodes;
using MegaCrit.Sts2.Core.Combat;
using MegaCrit.Sts2.Core.GameActions;
using MegaCrit.Sts2.Core.Entities.Creatures;
using MegaCrit.Sts2.Core.Entities.Orbs;
using MegaCrit.Sts2.Core.Entities.Players;
using MegaCrit.Sts2.Core.Models;
using MegaCrit.Sts2.Core.Models.Characters;
using MegaCrit.Sts2.Core.MonsterMoves.Intents;
using MegaCrit.Sts2.Core.MonsterMoves.MonsterMoveStateMachine;
using MegaCrit.Sts2.Core.Runs;

namespace Ninefold.Sim;

/// <summary>
/// Read-only snapshot of the live run. Every accessor is defensive: the simulation may be
/// queried between rooms, during a transition, or right after a run ends.
/// </summary>
public static partial class SimState
{
    public static JsonObject Capture()
    {
        JsonObject root = new()
        {
            ["t"] = DateTimeOffset.UtcNow.ToUnixTimeMilliseconds(),
            ["inRun"] = false,
            ["inCombat"] = false,
            ["runOver"] = false,
        };

        try
        {
            root["runOver"] = RunManager.Instance?.IsGameOver == true || RunManager.Instance?.HasRunEnded == true;
        }
        catch
        {
            root["runOver"] = false;
        }

        // Mid-transition the room objects are half torn down; only the cheap flags are safe to touch.
        try
        {
            if (RunManager.Instance?.IsChangingRooms == true)
            {
                root["inRun"] = RunManager.Instance.DebugOnlyGetState() != null;
                root["changing"] = true;
                root["awaiting"] = "moving";
                root["canAct"] = false;
                return root;
            }
        }
        catch
        {
            root["changing"] = true;
            root["awaiting"] = "moving";
            return root;
        }

        RunState? run;
        try
        {
            run = RunManager.Instance?.DebugOnlyGetState();
        }
        catch (Exception ex)
        {
            root["error"] = "runstate:" + ex.GetType().Name;
            return root;
        }

        if (run == null || run.Players.Count == 0)
        {
            return root;
        }

        root["inRun"] = true;
        root["seed"] = run.Rng.Seed.ToString();
        root["seedInput"] = SimBootstrapSettings.Current.Seed;
        root["actIndex"] = run.CurrentActIndex;
        root["act"] = SafeId(run.Act);
        if (run.CurrentMapCoord is MegaCrit.Sts2.Core.Map.MapCoord coord)
        {
            root["mapX"] = coord.col;
            root["mapY"] = coord.row;
        }
        root["floor"] = run.TotalFloor;

        Player player = run.Players[0];
        root["player"] = CapturePlayer(player);

        CombatManager? combat = CombatManager.Instance;
        bool inCombat = false;
        try
        {
            inCombat = combat != null && combat.IsInProgress;
        }
        catch
        {
            inCombat = false;
        }

        root["inCombat"] = inCombat;
        bool busy = false;
        try
        {
            // The queue can hold a stale entry after an out-of-band change; the executor is the
            // real gate, so only trust the queue while something is actually draining it.
            ActionExecutor? executor = RunManager.Instance?.ActionExecutor;
            busy = executor != null && (executor.IsRunning || executor.CurrentlyRunningAction != null);
        }
        catch
        {
            busy = false;
        }

        root["busy"] = busy;
        bool playPhase = false;
        try
        {
            playPhase = RunManager.Instance?.ActionQueueSynchronizer?.CombatState
                        == MegaCrit.Sts2.Core.Entities.Multiplayer.ActionSynchronizerCombatState.PlayPhase;
        }
        catch
        {
            playPhase = false;
        }

        root["playPhase"] = playPhase;
        bool canAct = false;
        try
        {
            canAct = inCombat && playPhase && !busy;
            root["playerActionsDisabled"] = combat!.PlayerActionsDisabled;
            root["readyToEndTurn"] = inCombat && combat!.IsPlayerReadyToEndTurn(player);
            root["canEndTurn"] = canAct && !combat!.PlayerActionsDisabled && !combat.IsPlayerReadyToEndTurn(player);
        }
        catch
        {
            canAct = false;
        }

        root["canAct"] = canAct;
        root["awaiting"] = SimFlows.Awaiting();
        JsonArray potions = new();
        foreach (MegaCrit.Sts2.Core.Models.PotionModel? potion in player.PotionSlots)
        {
            potions.Add(potion == null ? null : JsonValue.Create(potion.Id.Entry));
        }

        root["potions"] = potions;
        if (inCombat)
        {
            CombatState? combatState = combat!.DebugOnlyGetState();
            root["side"] = combatState?.CurrentSide.ToString() ?? "?";
            root["enemies"] = CaptureEnemies(combatState);
            root["hittable"] = combatState?.HittableEnemies.Count ?? 0;
            try
            {
                if (combatState != null)
                {
                    root["allies"] = new JsonArray(combatState.Allies.Where(ally => !ally.IsPlayer)
                        .Select(ally => (JsonNode?)CaptureCreature(ally)).ToArray());
                }
            }
            catch
            {
                // Pet models can be between setup and teardown.
            }
        }

        try
        {
            root["roomType"] = run.CurrentRoom?.RoomType.ToString() ?? "none";
            root["room"] = run.CurrentRoom?.Id.ToString() ?? "-";
        }
        catch
        {
            root["roomType"] = "?";
        }

        return root;
    }

    private static JsonObject CapturePlayer(Player player)
    {
        JsonObject node = new();
        Creature? creature = player.Creature;
        if (creature != null)
        {
            node["name"] = creature.Name;
            node["hp"] = creature.CurrentHp;
            node["maxHp"] = creature.MaxHp;
            node["block"] = creature.Block;
            node["powers"] = CapturePowers(creature);
        }

        node["gold"] = player.Gold;
        node["energy"] = player.PlayerCombatState?.Energy ?? 0;
        node["maxEnergy"] = player.MaxEnergy;
        node["character"] = SafeId(player.Character);
        node["phase"] = player.PlayerCombatState?.Phase.ToString() ?? "-";
        node["turn"] = player.PlayerCombatState?.TurnNumber ?? 0;
        node["relics"] = new JsonArray(player.Relics.Select(r => (JsonNode?)JsonValue.Create(SafeId(r))).ToArray());
        node["relicDetails"] = new JsonArray(player.Relics.Select(relic => (JsonNode?)new JsonObject
        {
            ["id"] = SafeId(relic),
            ["counter"] = relic.DisplayAmount,
            ["showCounter"] = relic.ShowCounter,
            ["status"] = relic.Status.ToString(),
        }).ToArray());
        node["masterDeck"] = CaptureDeck(player);

        PlayerCombatState? combatState = player.PlayerCombatState;
        if (combatState != null)
        {
            node["hand"] = CapturePile(combatState.Hand);
            node["drawPile"] = CapturePile(combatState.DrawPile);
            node["discardPile"] = CapturePile(combatState.DiscardPile);
            node["exhaustPile"] = CapturePile(combatState.ExhaustPile);
            node["draw"] = combatState.DrawPile.Cards.Count;
            node["discard"] = combatState.DiscardPile.Cards.Count;
            node["exhaust"] = combatState.ExhaustPile.Cards.Count;
            CaptureCombatResources(node, player, combatState);
        }

        return node;
    }

    private static void CaptureCombatResources(JsonObject node, Player player, PlayerCombatState combat)
    {
        try
        {
            if (player.Character is Regent || combat.Stars != 0)
            {
                node["stars"] = combat.Stars;
            }
        }
        catch
        {
            // Combat resources may not be initialized yet.
        }

        try
        {
            if (combat.OrbQueue is OrbQueue queue && (queue.Capacity > 0 || queue.Orbs.Count > 0))
            {
                node["orbs"] = new JsonArray(queue.Orbs.Select(orb => (JsonNode?)new JsonObject
                {
                    ["id"] = SafeId(orb),
                    ["passive"] = orb.PassiveVal,
                    ["evoke"] = orb.EvokeVal,
                }).ToArray());
            }
        }
        catch
        {
            // Orb values can depend on the combat state while it is being set up.
        }
    }

    private static JsonObject CaptureCard(CardModel card)
    {
        JsonObject entry = new()
        {
            ["id"] = SafeId(card),
            ["upgrade"] = card.CurrentUpgradeLevel,
            ["type"] = card.Type.ToString(),
            ["targetType"] = card.TargetType.ToString(),
        };
        if (card.Enchantment is EnchantmentModel enchantment)
        {
            entry["enchantment"] = SafeId(enchantment);
        }

        return entry;
    }

    /// <summary>Whole deck, sorted by id so the digest is stable.</summary>
    internal static JsonArray CaptureDeck(Player player)
    {
        JsonArray array = new();
        try
        {
            foreach (CardModel card in player.Deck.Cards.OrderBy(SafeId, StringComparer.Ordinal))
            {
                array.Add(CaptureCard(card));
            }
        }
        catch
        {
            // deck not ready
        }

        return array;
    }

    private static JsonArray CapturePile(MegaCrit.Sts2.Core.Entities.Cards.CardPile pile)
    {
        JsonArray array = new();
        foreach (CardModel card in pile.Cards)
        {
            JsonObject entry = CaptureCard(card);
            entry["costsX"] = card.EnergyCost.CostsX;
            entry["cost"] = card.EnergyCost.CostsX ? -1 : card.EnergyCost.GetAmountToSpend();
            entry["playable"] = SafePlayable(card);
            if (card.Affliction != null)
            {
                entry["affliction"] = SafeId(card.Affliction);
            }

            array.Add(entry);
        }

        return array;
    }

    private static JsonArray CaptureEnemies(MegaCrit.Sts2.Core.Combat.CombatState? state)
    {
        JsonArray array = new();
        if (state == null)
        {
            return array;
        }

        foreach (Creature enemy in state.Enemies)
        {
            JsonObject node = CaptureCreature(enemy);

            try
            {
                MoveState? move = enemy.Monster?.NextMove;
                if (move != null)
                {
                    node["intent"] = move.StateId;
                    JsonArray intents = new();
                    foreach (AbstractIntent intent in move.Intents)
                    {
                        JsonObject entry = new() { ["type"] = intent.GetType().Name };
                        if (intent is AttackIntent attack)
                        {
                            entry["damage"] = (double)attack.GetTotalDamage(state.PlayerCreatures, enemy);
                            entry["repeats"] = attack.Repeats;
                        }

                        intents.Add(entry);
                    }

                    node["intents"] = intents;
                }
            }
            catch
            {
                node["intent"] = "?";
            }

            array.Add(node);
        }

        return array;
    }

    private static JsonObject CaptureCreature(Creature creature) => new()
    {
        ["name"] = creature.Name,
        ["hp"] = creature.CurrentHp,
        ["maxHp"] = creature.MaxHp,
        ["block"] = creature.Block,
        ["dead"] = creature.IsDead,
        ["powers"] = CapturePowers(creature),
    };

    private static JsonArray CapturePowers(Creature creature)
    {
        JsonArray array = new();
        foreach (PowerModel power in creature.Powers)
        {
            array.Add(new JsonObject
            {
                ["id"] = SafeId(power),
                ["amount"] = power.Amount,
            });
        }

        return array;
    }

    internal static string SafeId(AbstractModel? model)
    {
        try
        {
            return model?.Id.Entry ?? "-";
        }
        catch
        {
            return "?";
        }
    }

    private static bool SafePlayable(CardModel card)
    {
        try
        {
            return card.CanPlay();
        }
        catch
        {
            return false;
        }
    }
}
