using System;
using System.Text;
using System.Text.Json.Nodes;
using System.Threading;
using System.Text.RegularExpressions;

namespace Ninefold.Sim;

internal static class SimHudFeed
{
    internal const int MaxBytes = 64 * 1024;
    private static JsonObject? _latest;
    private static JsonObject? _visuals;
    private static string? _runId;

    private static readonly object Gate = new();

    internal static void SetRun(string? runId)
    {
        SimArenaLayout.Instance?.Stage?.ClearStage();
        lock (Gate)
        {
            _runId = runId;
            Interlocked.Exchange(ref _latest, null);
            _visuals = null;
        }
    }

    internal static JsonObject Offer(JsonObject request, string line)
    {
        if (Encoding.UTF8.GetByteCount(line) > MaxBytes || request["payload"] is not JsonObject payload
            || !Bounded(payload, 0) || !ValidCompanion(payload))
            return SimHost.Error("ERR_INVALID_HUD_PAYLOAD", "Expected a bounded HUD payload object");
        lock (Gate)
        {
            if (_runId == null || SimHost.Text(request, "runId") != _runId
                || request.ContainsKey("launchId") && SimHost.Text(request, "launchId") != SimHost.LaunchId)
                return SimHost.Error("ERR_STALE_HUD_RUN", "HUD push does not belong to this run");
            Interlocked.Exchange(ref _latest, request);
            _visuals = payload;
        }
        return new JsonObject { ["received"] = true };
    }

    private static bool ValidCompanion(JsonObject payload)
    {
        if (!payload.ContainsKey("companion")) return true;
        if (payload["companion"] is not JsonObject companion ||
            !Regex.IsMatch(SimHost.Text(companion, "packId") ?? "", @"\A[a-z][a-z0-9_]{0,31}\z")) return false;
        foreach (var field in companion)
            if (field.Key is not ("packId" or "speech" or "emotion" or "muted" or "generation" or "audio" or "notice" or "state")) return false;
        return !companion.ContainsKey("audio") || companion["audio"] is JsonObject audio && (audio.Count == 4 || audio.Count == 5 && SimHost.Number<double>(audio, "duration_sec") is > 0 and <= 20) &&
            SimHost.Number<long>(audio, "generation") is >= 0 && SimHost.Number<long>(audio, "seq") is >= 0 &&
            SimHost.Text(audio, "format") == "wav" &&
            Regex.IsMatch(SimHost.Text(audio, "cacheId") ?? "", @"\A[0-9a-f]{64}\z");
    }

    internal static void InvalidateVisuals()
    {
        lock (Gate) _visuals = null;
    }

    internal static JsonObject? CurrentVisuals()
    {
        lock (Gate)
            return _visuals?["previewWindow"] is JsonObject window && SimProtocol.MatchesPreviewWindow(window)
                ? _visuals : null;
    }

    private static bool Bounded(JsonNode? value, int depth) => depth <= 5 && (value switch
    {
        JsonObject obj => obj.Count <= 32 && EveryProperty(obj, depth),
        JsonArray array => array.Count <= 16 && EveryItem(array, depth),
        JsonValue scalar => !scalar.TryGetValue(out string? text) || text == null || text.Length <= 8192,
        _ => true,
    });

    private static bool EveryProperty(JsonObject obj, int depth)
    {
        foreach (var property in obj)
        {
            if (property.Key.Length > 80) return false;
            int arrayLimit = (depth, property.Key) switch
            {
                (0, "callLogs") => 80,
                (0, "leaderboard") => 32,
                (1, "deck" or "relics" or "newRelicIndices" or "potions" or "relicDetails" or "potionDetails") => 2048,
                (1, "path") => 2048,
                _ => 16,
            };
            if (property.Value is JsonArray array)
            {
                if (array.Count > arrayLimit || !EveryItem(array, depth + 1)) return false;
            }
            else if (!Bounded(property.Value, depth + 1)) return false;
        }
        return true;
    }

    private static bool EveryItem(JsonArray array, int depth)
    {
        foreach (JsonNode? item in array)
            if (!Bounded(item, depth + 1)) return false;
        return true;
    }

    internal static JsonObject? Take()
    {
        JsonObject? request = Interlocked.Exchange(ref _latest, null);
        return request != null && SimHost.Text(request, "runId") == SimHost.RunId
            ? (JsonObject?)request["payload"] : null;
    }
}
