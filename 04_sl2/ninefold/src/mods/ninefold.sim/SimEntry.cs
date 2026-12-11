using System;
using System.Collections.Generic;
using System.Linq;
using System.Reflection;
using System.Text.Json.Nodes;
using SysEnv = System.Environment;
using Godot;
using HarmonyLib;
using MegaCrit.Sts2.Core.Logging;
using MegaCrit.Sts2.Core.Modding;
using MegaCrit.Sts2.Core.Models;
using MegaCrit.Sts2.Core.Models.Characters;
using MegaCrit.Sts2.Core.Nodes.Debug;
using MegaCrit.Sts2.Core.Saves;
using MegaCrit.Sts2.Core.Timeline;

namespace Ninefold.Sim;

/// <summary>
/// Simulation host: opens the debug console, supplies bootstrap settings so runs can start
/// without a menu, and exposes a loopback JSON control port.
/// </summary>
[ModInitializer(nameof(SimEntry.Init))]
public static class SimEntry
{
    public const string Version = "0.4.4";
    public const string Product = "Ninefold Echoes";
    public const string Protocol = "0.4";

    public static bool QuitRequested => SimHost.ShuttingDown;

    private static bool _startupUnlockAttempted;

    public static void Init()
    {
        Harmony harmony = new("ninefold.sim");

        if (SimHost.Strict || SimArenaLayout.Requested || DisplayServer.GetName() == "headless")
            SimArenaPatches.InstallAssetLoading(harmony);
        if (SimArenaLayout.Requested) SimArenaPatches.Install(harmony);
        SimHost.Patch(harmony);
        if (!SimHost.Strict) PatchConsoleGate(harmony);
        PatchBootstrapSettings(harmony);
        if (SysEnv.GetEnvironmentVariable("NINEFOLD_UNLOCK_ALL") != "0")
        {
            harmony.Patch(AccessTools.Method(typeof(SaveManager), nameof(SaveManager.InitProgressData)),
                postfix: new HarmonyMethod(AccessTools.Method(typeof(SimEntry), nameof(UnlockStartupProfile))));
        }
        SimFlows.Patch(harmony);
        SimDeterminismProbe.Patch(harmony);

        ApplyBranding();
        ConfigureFromEnv();
        if (SimHost.LaunchMode == "bootstrap" && Godot.OS.GetCmdlineUserArgs().Contains("--enable-spire-bridge"))
            Spire.SpireBridge.Prepare(true);

        int port = int.TryParse(SysEnv.GetEnvironmentVariable("NINEFOLD_PORT"), out int parsed)
            ? parsed
            : 8770;
        SimRpc.Start(port);

    }

    private static void PatchConsoleGate(Harmony harmony)
    {
        MethodInfo? ready = AccessTools.Method(typeof(NDevConsole), "_Ready");
        if (ready == null)
        {
            Log.Warn("[ninefold] NDevConsole._Ready missing", 0);
            return;
        }

        harmony.Patch(ready, postfix: new HarmonyMethod(
            AccessTools.Method(typeof(SimEntry), nameof(ForceFullConsole))));
    }

    private static void ForceFullConsole(NDevConsole __instance)
    {
        FieldInfo? field = AccessTools.Field(typeof(NDevConsole), "_devConsole");
        field?.SetValue(__instance, new MegaCrit.Sts2.Core.DevConsole.DevConsole(true));
    }

    private static void PatchBootstrapSettings(Harmony harmony)
    {
        MethodInfo? get = AccessTools.Method(typeof(BootstrapSettingsUtil), nameof(BootstrapSettingsUtil.Get));
        if (get == null)
        {
            Log.Warn("[ninefold] BootstrapSettingsUtil.Get missing", 0);
            return;
        }

        harmony.Patch(get, postfix: new HarmonyMethod(
            AccessTools.Method(typeof(SimEntry), nameof(ProvideSettings))));
    }

    private static void ProvideSettings(ref Type? __result)
    {
        __result = typeof(SimBootstrapSettings);
    }

    private static void ApplyBranding()
    {
        string title = SysEnv.GetEnvironmentVariable("NINEFOLD_TITLE") ?? "杀戮尖塔2模拟";
        try
        {
            DisplayServer.WindowSetTitle(title);
        }
        catch (Exception ex)
        {
            Log.Warn("[ninefold] title: " + ex.Message, 0);
        }
    }

    private static void ConfigureFromEnv()
    {
        SimBootstrapSettings.Configure(
            SysEnv.GetEnvironmentVariable("NINEFOLD_CHARACTER"),
            SysEnv.GetEnvironmentVariable("NINEFOLD_ACT"),
            SysEnv.GetEnvironmentVariable("NINEFOLD_ROOM"),
            int.TryParse(SysEnv.GetEnvironmentVariable("NINEFOLD_ASCENSION"), out int asc) ? asc : 0,
            SysEnv.GetEnvironmentVariable("NINEFOLD_SEED"));
        Log.Info($"[ninefold] env config seed={SimBootstrapSettings.Current.Seed ?? "<random>"} char={SysEnv.GetEnvironmentVariable("NINEFOLD_CHARACTER") ?? "-"} act={SysEnv.GetEnvironmentVariable("NINEFOLD_ACT") ?? "-"} room={SimBootstrapSettings.Current.RoomType} asc={SimBootstrapSettings.Current.Ascension}", 0);
    }

    internal static void DisableFtue()
    {
        try
        {
            MegaCrit.Sts2.Core.Saves.SaveManager.Instance.Progress.EnableFtues = false;

            // Headless cannot click FTUE popups away and they pin PlayerActionsDisabled, so mark
            // every known tutorial as seen rather than waiting for a player.
            int marked = 0;
            foreach (Type type in typeof(MegaCrit.Sts2.Core.Nodes.Ftue.NFtue).Assembly.GetTypes())
            {
                if (!type.IsSubclassOf(typeof(MegaCrit.Sts2.Core.Nodes.Ftue.NFtue)))
                {
                    continue;
                }

                const System.Reflection.BindingFlags Flags =
                    System.Reflection.BindingFlags.Public | System.Reflection.BindingFlags.NonPublic
                    | System.Reflection.BindingFlags.Static;

                if (type.GetField("id", Flags)?.GetRawConstantValue() is string id && id.Length > 0)
                {
                    MegaCrit.Sts2.Core.Saves.SaveManager.Instance.MarkFtueAsComplete(id);
                    marked++;
                }
            }

            Log.Info($"[ninefold] ftues disabled, {marked} marked seen", 0);
        }
        catch (Exception ex)
        {
            Log.Warn("[ninefold] ftue: " + ex.Message, 0);
        }
    }

    // Command-line bootstrap can capture the run's unlock state before the RPC pump's first frame.
    private static void UnlockStartupProfile()
    {
        if (_startupUnlockAttempted)
        {
            return;
        }

        _startupUnlockAttempted = true;
        try
        {
            UnlockAllProgress();
        }
        catch (Exception ex)
        {
            Log.Warn("[ninefold] startup progress unlock: " + ex, 0);
        }
    }

    internal static JsonObject UnlockAllProgress()
    {
        SaveManager saveManager = SaveManager.Instance;
        ProgressState progress = saveManager.Progress;
        IReadOnlyList<string> epochIds = EpochModel.AllEpochIds;
        foreach (string epochId in epochIds)
        {
            if (!progress.IsEpochRevealed(epochId))
            {
                saveManager.ObtainEpochOverride(epochId, EpochState.Revealed);
            }
        }

        const int MAX_ASCENSION = 10;
        progress.MaxMultiplayerAscension = MAX_ASCENSION;
        progress.MaxBlitzAscension = 5;
        int characters = 0;
        foreach (CharacterModel character in ModelDb.AllCharacters)
        {
            progress.GetOrCreateCharacterStats(character.Id).MaxAscension = MAX_ASCENSION;
            characters++;
        }

        ModelId ironcladId = ModelDb.GetId<Ironclad>();
        int monsters = 0;
        foreach (MonsterModel monster in ModelDb.Monsters)
        {
            EnemyStats stats = progress.GetOrCreateEnemyStats(monster.Id);
            if (stats.FightStats.Count == 0)
            {
                stats.FightStats.Add(new FightStats { Character = ironcladId, Wins = 1 });
            }

            monsters++;
        }

        JsonObject result = new()
        {
            ["ok"] = true,
            ["epochs"] = epochIds.Count,
            ["characters"] = characters,
            ["maxAscension"] = MAX_ASCENSION,
            ["cards"] = MarkAllSeen(ModelDb.AllCards, progress.MarkCardAsSeen),
            ["relics"] = MarkAllSeen(ModelDb.AllRelics, progress.MarkRelicAsSeen),
            ["potions"] = MarkAllSeen(ModelDb.AllPotions, progress.MarkPotionAsSeen),
            ["events"] = MarkAllSeen(ModelDb.AllEvents, progress.MarkEventAsSeen),
            ["monsters"] = monsters,
            ["acts"] = MarkAllSeen(ModelDb.Acts, progress.MarkActAsSeen),
        };

        saveManager.SaveProgressFile();
        Log.Info("[ninefold] progress unlocked " + result.ToJsonString(), 0);
        return result;
    }

    private static int MarkAllSeen(IEnumerable<AbstractModel> models, Func<ModelId, bool> markSeen)
    {
        int count = 0;
        foreach (AbstractModel model in models)
        {
            markSeen(model.Id);
            count++;
        }

        return count;
    }

    public static void RequestQuit()
    {
        if (SimArenaLayout.Instance is { } arena)
        {
            arena.RequestShutdown();
            return;
        }

        SimHost.ShuttingDown = true;
        Engine.GetMainLoop()?.CallDeferred("quit", 0);
    }

    public static JsonObject Describe()
    {
        JsonObject info = new()
        {
            ["version"] = Version,
            ["product"] = Product,
            ["protocol"] = Protocol,
            ["port"] = SimRpc.Port,
            ["pid"] = SysEnv.ProcessId,
            ["launchId"] = SimHost.LaunchId,
            ["launchMode"] = SimHost.LaunchMode,
            ["hostPhase"] = SimHost.Phase,
            ["shuttingDown"] = SimHost.ShuttingDown,
            ["runId"] = SimHost.RunId,
            ["startEpoch"] = SimHost.StartEpoch,
            ["platform"] = Godot.OS.GetName().ToLowerInvariant(),
            ["userDataDir"] = ProjectSettings.GlobalizePath("user://"),
            ["fastMode"] = SimHost.FastMode,
            ["timeScale"] = Engine.TimeScale,
            ["windowMode"] = SimHost.WindowMode,
            ["characters"] = new JsonArray(MegaCrit.Sts2.Core.Models.ModelDb.AllCharacters
                .Select(c => (JsonNode?)JsonValue.Create(c.Id.Entry)).ToArray()),
            ["acts"] = new JsonArray(MegaCrit.Sts2.Core.Models.ModelDb.Acts
                .Select(a => (JsonNode?)JsonValue.Create(a.Id.Entry)).ToArray()),
        };

        info["embedMode"] = SimArenaLayout.Requested;
        SimArenaLayout.Instance?.Describe(info);
        SimHost.DescribeControl(info);
        ((JsonArray)info["capabilities"]!).Add("spire_bridge");
        return info;
    }

}
