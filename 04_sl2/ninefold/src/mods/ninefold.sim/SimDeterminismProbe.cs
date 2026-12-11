using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Threading.Tasks;
using Godot;
using HarmonyLib;
using MegaCrit.Sts2.Core.Entities.Players;
using MegaCrit.Sts2.Core.Entities.Rngs;
using MegaCrit.Sts2.Core.Helpers;
using MegaCrit.Sts2.Core.Logging;
using MegaCrit.Sts2.Core.Models;
using MegaCrit.Sts2.Core.Nodes;
using MegaCrit.Sts2.Core.Nodes.CommonUi;
using MegaCrit.Sts2.Core.Nodes.Screens.MainMenu;
using MegaCrit.Sts2.Core.Rewards;
using MegaCrit.Sts2.Core.Rooms;
using MegaCrit.Sts2.Core.Runs;
using MegaCrit.Sts2.Core.Saves;
using MegaCrit.Sts2.Core.Timeline;

namespace Ninefold.Sim;

internal static class SimDeterminismProbe
{
    public static bool Enabled { get; } = System.Environment.GetEnvironmentVariable("NINEFOLD_DETERMINISM_PROBE") == "1";

    private static bool _cleanupAfterAccept;

    internal static JsonObject ProbeCleanup(bool afterAccept)
    {
        if (SimHost.LiveRun() == null) return SimHost.Error("ERR_RUN_LOST", "No live run");
        if (afterAccept) _cleanupAfterAccept = true;
        else RunManager.Instance.CleanUp();
        return SimProtocol.Done();
    }

    internal static void AfterAccepted()
    {
        if (!_cleanupAfterAccept) return;
        _cleanupAfterAccept = false;
        RunManager.Instance.CleanUp();
    }

    public static void Patch(Harmony harmony)
    {
        if (!Enabled)
        {
            return;
        }

        harmony.Patch(AccessTools.Method(typeof(RunState), nameof(RunState.CreateForNewRun)),
            postfix: Probe(nameof(RunCreated)));
        harmony.Patch(AccessTools.Method(typeof(EncounterModel), nameof(EncounterModel.GenerateMonstersWithSlots)),
            prefix: Probe(nameof(BeforeEncounter)), postfix: Probe(nameof(AfterEncounter)));
        harmony.Patch(AccessTools.Method(typeof(RewardsSet), nameof(RewardsSet.WithRewardsFromRoom)),
            prefix: Probe(nameof(BeforeRoomRewards)), postfix: Probe(nameof(AfterRoomRewards)));
        harmony.Patch(AccessTools.Method(typeof(RewardsSet), nameof(RewardsSet.GenerateWithoutOffering)),
            prefix: Probe(nameof(BeforePopulate)), postfix: Probe(nameof(AfterPopulate)));
    }

    private static HarmonyMethod Probe(string name) => new(AccessTools.Method(typeof(SimDeterminismProbe), name));

    private static void RunCreated(RunState __result) => Record("run.created", __result);

    private static void BeforeEncounter(EncounterModel __instance, IRunState runState)
    {
        if (runState is RunState run)
        {
            Record("encounter.before", run, __instance);
        }
    }

    private static void AfterEncounter(EncounterModel __instance, IRunState runState)
    {
        if (runState is RunState run)
        {
            Record("encounter.after", run, __instance,
                __instance.MonstersWithSlots.Select(monster => new { id = monster.Item1.Id.Entry, slot = monster.Item2 }).ToArray());
        }
    }

    private static void BeforeRoomRewards(RewardsSet __instance, AbstractRoom room) =>
        RecordRewards("rewards.room.before", __instance, room);

    private static void AfterRoomRewards(RewardsSet __instance, AbstractRoom room) =>
        RecordRewards("rewards.room.after", __instance, room);

    private static void BeforePopulate(RewardsSet __instance) =>
        RecordRewards("rewards.populate.before", __instance, __instance.Room);

    private static void AfterPopulate(RewardsSet __instance, ref Task __result)
    {
        if (__instance.Room is CombatRoom)
        {
            __result = RecordAfterPopulate(__result, __instance);
        }
    }

    private static async Task RecordAfterPopulate(Task generation, RewardsSet rewards)
    {
        await generation;
        RecordRewards("rewards.populate.after", rewards, rewards.Room);
    }

    private static void RecordRewards(string stage, RewardsSet rewards, AbstractRoom? room)
    {
        if (room is CombatRoom combat && rewards.Player.RunState is RunState run)
        {
            var data = new
            {
                potionOdds = rewards.Player.PlayerOdds.PotionReward.CurrentValue,
                baseCardPool = CardCreationOptions.ForRoom(rewards.Player, room.RoomType)
                    .GetPossibleCards(rewards.Player).Select(card => card.Id.Entry).ToArray(),
                rewards = rewards.Rewards.Select(reward => new
                {
                    type = reward.GetType().Name,
                    gold = reward is GoldReward gold ? (int?)gold.Amount : null,
                    cards = reward is CardReward cards ? cards.Cards.Select(card => card.Id.Entry).ToArray() : null,
                    potion = reward is PotionReward potion ? potion.Potion?.Id.Entry : null,
                }).ToArray(),
            };
            Record(stage, run, combat.Encounter, data);
        }
    }

    private static object Stream(ulong setSeed, Enum type, SerializableRng rng) => new
    {
        seed = unchecked(setSeed + StringHelper.GetDeterministicHashCode(StringHelper.SnakeCase(type.ToString()))),
        counter = rng.counter,
        state = new[] { rng.state0, rng.state1, rng.state2, rng.state3 },
    };

    private static void Record(string stage, RunState run, EncounterModel? encounter = null, object? data = null)
    {
        var snapshot = new
        {
            schema = 1,
            stage,
            seed = run.Rng.StringSeed,
            runSeed = run.Rng.Seed,
            act = run.Act.Id.Entry,
            acts = run.Acts.Select(act => act.Id.Entry).ToArray(),
            floor = run.TotalFloor,
            ascension = run.AscensionLevel,
            encounter = encounter?.Id.Entry,
            runRng = Enum.GetValues<RunRngType>().ToDictionary(type => type.ToString(),
                type => Stream(run.Rng.Seed, type, run.Rng.GetRng(type).ToSerializable())),
            players = run.Players.Select(player => new
            {
                character = player.Character.Id.Entry,
                unlocks = new
                {
                    epochs = player.UnlockState.ToSerializable().UnlockedEpochs.OrderBy(id => id, StringComparer.Ordinal).ToArray(),
                    runs = player.UnlockState.NumberOfRuns,
                    characters = player.UnlockState.Characters.Select(character => character.Id.Entry).ToArray(),
                },
                rng = Enum.GetValues<PlayerRngType>().ToDictionary(type => type.ToString(),
                    type => Stream(player.PlayerRng.Seed, type, player.PlayerRng.GetRng(type).ToSerializable())),
            }).ToArray(),
            data,
        };
        Log.Info("[ninefold] determinism " + JsonSerializer.Serialize(snapshot), 0);
    }

    public static JsonObject CaptureStartup()
    {
        NGame? game = NGame.Instance;
        SaveManager save = SaveManager.Instance;
        if (game?.GameStartupComplete.IsCompletedSuccessfully != true || !save.IsPrefsLoaded)
        {
            return new JsonObject { ["ready"] = false };
        }

        ProgressState progress = save.Progress;
        var settings = save.SettingsSave;
        var modSettings = settings.ModSettings;
        var modal = NModalContainer.Instance?.OpenModal;
        return JsonSerializer.SerializeToNode(new
        {
            ready = true,
            scene = game.RootSceneContainer.CurrentScene?.GetType().Name,
            menu = game.RootSceneContainer.CurrentScene is NMainMenu,
            transitioning = game.Transition.InTransition,
            modal = modal?.GetType().Name,
            display = DisplayServer.GetName(),
            profile = save.CurrentProfileId,
            hasRunSave = save.HasRunSave,
            fullscreen = settings.Fullscreen,
            window = new[] { settings.WindowSize.X, settings.WindowSize.Y },
            limitBackgroundFps = settings.LimitFpsInBackground,
            seenEa = settings.SeenEaDisclaimer,
            modsEnabled = modSettings?.PlayerAgreedToModLoading,
            enabledMods = modSettings?.ModList.Where(mod => mod.IsEnabled).Select(mod => mod.Id).ToArray(),
            fastMode = save.PrefsSave.FastMode.ToString(),
            muteInBackground = save.PrefsSave.MuteInBackground,
            ftues = progress.EnableFtues,
            epochs = new { revealed = EpochModel.AllEpochIds.Count(save.IsEpochRevealed), total = EpochModel.AllEpochIds.Count },
            characters = ModelDb.AllCharacters.ToDictionary(character => character.Id.Entry,
                character => progress.GetStatsForCharacter(character.Id)?.MaxAscension),
            compendium = new
            {
                available = save.IsCompendiumAvailable(),
                cards = Coverage(ModelDb.AllCards, progress.DiscoveredCards),
                relics = Coverage(ModelDb.AllRelics, progress.DiscoveredRelics),
                potions = Coverage(ModelDb.AllPotions, progress.DiscoveredPotions),
                events = Coverage(ModelDb.AllEvents, progress.DiscoveredEvents),
                acts = Coverage(ModelDb.Acts, progress.DiscoveredActs),
                monsters = Coverage(ModelDb.Monsters, progress.EnemyStats.Values.Where(stats => stats.TotalWins > 0).Select(stats => stats.Id)),
                decimillipede = progress.EncounterStats.TryGetValue(ModelDb.GetId<MegaCrit.Sts2.Core.Models.Encounters.DecimillipedeElite>(), out var encounter)
                    && encounter.TotalWins > 0,
            },
        })!.AsObject();
    }

    private static object Coverage(IEnumerable<AbstractModel> models, IEnumerable<ModelId> discovered)
    {
        var all = models.Select(model => model.Id).ToHashSet();
        return new { seen = all.Intersect(discovered).Count(), total = all.Count };
    }
}
