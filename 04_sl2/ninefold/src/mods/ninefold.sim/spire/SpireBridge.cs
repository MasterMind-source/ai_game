using System;
using System.IO;
using System.Text.Json.Nodes;
using HarmonyLib;
using MegaCrit.Sts2.Core.Rooms;
using MegaCrit.Sts2.Core.Runs;
using SpireHost.Driver;
using SpireHost.Obs.Encoding;
using SpireHost.Obs.Schema;
using SpireHost.Obs.Vocab;

namespace Ninefold.Sim.Spire;

internal static class SpireBridge
{
    // SpireAdvisor's base profile plus publicly known draw positions.
    internal const int ResetFlags = ResetFlag.AutoSingle | ResetFlag.MapInCombat | ResetFlag.UpgradePreviews
        | ResetFlag.TargetPreviews | ResetFlag.Forecast | ResetFlag.Calc | ResetFlag.KnownDrawPositions;
    internal static (int ResetFlags, bool FullSelection) ResolveProfile(JsonObject? expected)
    {
        int flags = expected == null ? ResetFlags : SimHost.Value<int>(expected, "resetFlags") ?? -1;
        return flags switch
        {
            ResetFlags => (ResetFlags, false),
            16775963 => (16775963, true),
            134216475 => (134216475, true),
            _ => throw new InvalidDataException($"Unsupported Spire resetFlags: {flags}"),
        };
    }
    private static readonly Harmony Hooks = new("ninefold.sim.spire.observation");
    private static Templates? _templates;
    private static ObsEncoder? _encoder;
    private static int _episode;
    internal static RunContext? Context { get; private set; }
    internal static bool Enabled { get; private set; }

    internal static void Prepare(bool enabled)
    {
        Reset();
        if (!enabled) return;
        try
        {
            VocabSet vocab = VocabSet.FromJson(ReadJson("vocab.json"));
            if (ReadJson("catalog.json") is not JObj catalog
                || !catalog.TryGetValue("vocab_hash", out object? hash)
                || unchecked((int)Convert.ToInt64(hash)) != vocab.Hash)
                throw new InvalidDataException("Spire catalog vocabulary hash mismatch");
            using Stream english = Resource("fair-localization-eng.json");
            if (vocab.GameVersion != "v0.114.0" || LocText.LoadEnglishBaseline(english) == 0)
                throw new InvalidDataException("Expected v0.114.0 vocabulary and English localization baseline");

            DrawKnowledgeTracker.Install();
            IntentTracker.Install(Hooks);
            PreviewCloneGuard.Install(Hooks);
            var setup = AccessTools.DeclaredMethod(typeof(RunManager), nameof(RunManager.SetUpNewSingleplayer))
                ?? throw new MissingMethodException("RunManager.SetUpNewSingleplayer");
            Hooks.Patch(setup, prefix: new HarmonyMethod(AccessTools.DeclaredMethod(typeof(SpireBridge), nameof(BeginRun))));

            _templates = new Templates();
            _encoder = new ObsEncoder(vocab, _templates)
            {
                CatalogHash = CanonicalJson.Hash(catalog),
                Options = EncoderOptions.FromResetFlags(ResetFlags, 0, -1),
            };
            Enabled = true;
        }
        catch
        {
            Release();
            throw;
        }
    }

    private static Stream Resource(string name) => typeof(SpireBridge).Assembly.GetManifestResourceStream("vocab/" + name)
        ?? throw new FileNotFoundException("Missing bundled Spire vocabulary: " + name);

    private static object? ReadJson(string name)
    {
        using Stream stream = Resource(name);
        using StreamReader reader = new(stream);
        return CanonicalJson.Parse(reader.ReadToEnd());
    }

    private static void BeginRun(RunState state)
    {
        _templates!.ClearCache();
        LocText.ClearCache();
        DrawKnowledgeTracker.ResetTransientState();
        IntentTracker.Reset();
        Context = new RunContext(state, new EpisodeCounters());
        _episode++;
    }

    internal static void Reset()
    {
        if (Enabled) Release();
    }

    private static void Release()
    {
        Enabled = false;
        Hooks.UnpatchAll(Hooks.Id);
        DrawKnowledgeTracker.Uninstall();
        IntentTracker.Reset();
        Context?.DrawKnowledge.Clear();
        Context = null;
        _templates?.ClearCache();
        LocText.ClearCache();
        _templates = null;
        _encoder = null;
    }

    internal static void RecordWin(CombatRoom room)
    {
        if (Context is not { } context) return;
        EpisodeCounters counters = context.Counters;
        counters.CombatsWon++;
        if (room.RoomType == RoomType.Elite) counters.ElitesWon++;
        if (room.RoomType == RoomType.Boss) counters.BossesWon++;
        counters.LastWonRoomType = (int)room.RoomType;
        counters.LastWonTotalFloor = context.Run.TotalFloor;
    }

    internal static JsonObject Encode(Decision decision, int step, JsonObject? expected)
    {
        if (Context == null || _encoder == null)
            throw new InvalidOperationException("Spire tracking context was not initialized before run setup");
        if (DrawKnowledgeTracker.PatchCount != DrawKnowledgeTracker.ExpectedPatchCount)
            throw new InvalidOperationException("KnownDrawPositions (bit 11) requires all 15 DrawKnowledge patches");

        int flags = ResolveProfile(expected).ResetFlags;
        _encoder.Options = EncoderOptions.FromResetFlags(flags, 0, -1);
        decision.Episode = Context;
        decision.Seal(allowAbandon: true);
        long unmappedRefs = _encoder.Stats.UnmappedActionRefs;
        using (PreviewCloneGuard.Enter(decision))
            _encoder.EncodeDecision(decision, _episode, step, 0);
        if (_encoder.Stats.UnmappedActionRefs != unmappedRefs)
            throw new InvalidDataException("Spire encoder could not resolve a model action reference");

        int[] header = _encoder.Writer.Header;
        if (header[Hd.NActions] != decision.Actions.Count || (header[Hd.Flags] & FrameFlag.Overflow) != 0)
            throw new InvalidDataException("Spire observation table overflow");
        JsonObject frame = new()
        {
            ["resetFlags"] = flags, ["tableCount"] = header[Hd.NTables],
            ["vocabHash"] = header[Hd.VocabHash], ["catalogHash"] = header[Hd.CatalogHash],
            ["legalCount"] = header[Hd.NActions], ["drawPatchCount"] = DrawKnowledgeTracker.PatchCount,
        };
        if (expected != null)
            foreach (string field in new[] { "resetFlags", "tableCount", "vocabHash", "catalogHash" })
                if (SimHost.Value<int>(expected, field) != SimHost.Value<int>(frame, field))
                    throw new InvalidDataException($"Spire frame {field} mismatch: expected {expected[field]}, produced {frame[field]}");

        frame["frameB64"] = Convert.ToBase64String(_encoder.Payload);
        SpireActionMapper.Map(decision, frame);
        return frame;
    }
}
