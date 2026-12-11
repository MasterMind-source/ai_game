using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Diagnostics;
using System.Linq;
using System.Reflection;
using Godot;
using HarmonyLib;
using MegaCrit.Sts2.Core.Assets;
using MegaCrit.Sts2.Core.Audio.Debug;
using MegaCrit.Sts2.Core.Entities.Creatures;
using MegaCrit.Sts2.Core.Helpers;
using MegaCrit.Sts2.Core.Nodes;
using MegaCrit.Sts2.Core.Nodes.Audio;
using MegaCrit.Sts2.Core.Nodes.Combat;
using MegaCrit.Sts2.Core.Nodes.CommonUi;
using MegaCrit.Sts2.Core.Nodes.Debug;
using MegaCrit.Sts2.Core.Nodes.GodotExtensions;
using MegaCrit.Sts2.Core.Nodes.Reaction;
using MegaCrit.Sts2.Core.Nodes.Rooms;
using MegaCrit.Sts2.Core.Nodes.Screens.CharacterSelect;
using MegaCrit.Sts2.Core.Nodes.Screens.MainMenu;
using MegaCrit.Sts2.Core.Nodes.Screens.Settings;
using MegaCrit.Sts2.Core.Nodes.Vfx;

namespace Ninefold.Sim;

internal static class SimArenaPatches
{
    private static readonly Action<AssetLoadingSession, Resource?, string> CacheAsset =
        AccessTools.MethodDelegate<Action<AssetLoadingSession, Resource?, string>>(
            AccessTools.Method(typeof(AssetLoadingSession), "AddToCache"));

    internal static void Install(Harmony harmony)
    {
        SimArenaLayout.CheckShell();
        harmony.Patch(AccessTools.DeclaredMethod(typeof(NGame), nameof(NGame.Quit)),
            prefix: Hook(nameof(RouteQuit)));
        if (SimHost.Persistent)
        {
            harmony.Patch(AccessTools.DeclaredMethod(typeof(NAudioManager), nameof(NAudioManager.SetMasterVol)),
                prefix: Hook(nameof(MuteLobby)));
            harmony.Patch(AccessTools.DeclaredMethod(typeof(NDebugAudioManager), nameof(NDebugAudioManager.SetMasterAudioVolume)),
                prefix: Hook(nameof(MuteLobby)));
        }
        var block = Hook(nameof(Block));
        foreach (var method in new[]
        {
            AccessTools.Method(typeof(NGame), nameof(NGame.ApplyDisplaySettings)),
            AccessTools.Method(typeof(NGame), "ToggleFullscreen"),
            AccessTools.Method(typeof(NGame), "OnWindowChange"),
            AccessTools.Method(typeof(NMainMenu), "OnWindowChange"),
            AccessTools.Method(typeof(NGlobalUi), "OnWindowChange"),
            AccessTools.Method(typeof(NDebugAspectRatio), "OnWindowChange"),
        })
            harmony.Patch(method, prefix: block);

        foreach (var type in new[]
        {
            typeof(NFullscreenTickbox), typeof(NResolutionDropdown), typeof(NDisplayDropdown),
            typeof(NAspectRatioDropdown), typeof(NWindowResizeTickbox), typeof(NResetGraphicsButton),
        })
            harmony.Patch(AccessTools.DeclaredMethod(type, "_Ready"), postfix: Hook(nameof(DisableDisplayControl)));
        harmony.Patch(AccessTools.Method(typeof(NClickableControl), nameof(NClickableControl.Enable)),
            prefix: Hook(nameof(AllowEnable)));

        foreach (var type in new[] { typeof(NCombatSceneContainer), typeof(NCharacterSelectScreenBg), typeof(NMainMenuBg) })
        {
            harmony.Patch(AccessTools.DeclaredMethod(type, "OnWindowChange"), transpiler: Hook(nameof(UseGameSize)));
            harmony.Patch(AccessTools.DeclaredMethod(type, "_Ready"), postfix: Hook(nameof(InitializeBackground)));
        }
        harmony.Patch(AccessTools.DeclaredMethod(typeof(NBackButton), "OnWindowChange"),
            transpiler: Hook(nameof(UseGameContentSize)));
        harmony.Patch(AccessTools.AsyncMoveNext(AccessTools.Method(typeof(NSweepingBeamVfx), "PlaySequence")),
            transpiler: Hook(nameof(RedirectSweepImpact)));
        harmony.Patch(AccessTools.Method(typeof(NDamageNumVfx), nameof(NDamageNumVfx.Create),
                new[] { typeof(Creature), typeof(int), typeof(bool) }),
            transpiler: Hook(nameof(UseDamageViewport)));
        harmony.Patch(AccessTools.Method(typeof(NReactionWheel), "WarpMouseBackToOriginalPosition"),
            prefix: Hook(nameof(WarpReactionMouse)));
    }

    private static HarmonyMethod Hook(string method) => new(AccessTools.Method(typeof(SimArenaPatches), method));
    private static bool Block() => false;

    private static bool RouteQuit()
    {
        if (SimArenaLayout.Instance is not { FinishingShutdown: false }) return true;
        SimEntry.RequestQuit();
        return false;
    }

    private static void MuteLobby(ref float __0)
    {
        if (SimArenaLayout.Instance?.InLobby != false) __0 = 0;
    }

    internal static void InstallAssetLoading(Harmony harmony)
    {
        harmony.Patch(AccessTools.DeclaredMethod(typeof(AssetLoadingSession), "ProcessLoadingQueue"),
            prefix: Hook(nameof(LoadAssetsOnMainThread)));
        harmony.Patch(AccessTools.DeclaredMethod(typeof(AssetLoadingSession), "ProcessVfxQueue"),
            prefix: Hook(nameof(LoadVfxOnMainThread)));
    }

    // Shared scene dependencies can overlap worker-pool tasks in the shipped loader.
    // Load on the scene thread with a per-frame budget, using the stock cache.
    private static bool LoadAssetsOnMainThread(AssetLoadingSession __instance, Queue<string> ____toLoad,
        ConcurrentDictionary<string, Resource> ____cache) => LoadBatch(__instance, ____toLoad, ____cache, 16);

    private static bool LoadVfxOnMainThread(AssetLoadingSession __instance, Queue<string> ____vfxScenes,
        ConcurrentDictionary<string, Resource> ____cache) => LoadBatch(__instance, ____vfxScenes, ____cache, 1);

    private static bool LoadBatch(AssetLoadingSession session, Queue<string> pending,
        ConcurrentDictionary<string, Resource> cache, int limit)
    {
        long started = Stopwatch.GetTimestamp();
        for (int loaded = 0; loaded < limit && pending.TryDequeue(out string? path);)
        {
            if (cache.ContainsKey(path)) continue;
            CacheAsset(session, ResourceLoader.Load<Resource>(path), path);
            loaded++;
            if (Stopwatch.GetElapsedTime(started).TotalMilliseconds >= 2) break;
        }
        return false;
    }

    private static void DisableDisplayControl(NClickableControl __instance)
    {
        __instance.Disable();
        __instance.FocusMode = Control.FocusModeEnum.None;
        __instance.MouseFilter = Control.MouseFilterEnum.Ignore;
    }

    private static bool AllowEnable(NClickableControl __instance) =>
        __instance is not (NFullscreenTickbox or NResolutionDropdown or NDisplayDropdown
            or NAspectRatioDropdown or NWindowResizeTickbox or NResetGraphicsButton);

    private static void InitializeBackground(Control __instance) => __instance.Call("OnWindowChange");

    private static IEnumerable<CodeInstruction> UseGameSize(IEnumerable<CodeInstruction> instructions) =>
        ReplaceCall(instructions, AccessTools.PropertyGetter(typeof(Window), nameof(Window.Size)), nameof(GameSize));

    private static IEnumerable<CodeInstruction> UseGameContentSize(IEnumerable<CodeInstruction> instructions) =>
        ReplaceCall(instructions, AccessTools.PropertyGetter(typeof(Window), nameof(Window.ContentScaleSize)), nameof(GameSize));

    private static Vector2I GameSize(Window window) =>
        SimArenaLayout.GameViewport is { } viewport ? (Vector2I)viewport.GetVisibleRect().Size : window.ContentScaleSize;

    private static IEnumerable<CodeInstruction> RedirectSweepImpact(IEnumerable<CodeInstruction> instructions) =>
        ReplaceCall(instructions, AccessTools.Method(typeof(GodotTreeExtensions), nameof(GodotTreeExtensions.AddChildSafely)),
            nameof(AddSweepImpact));

    private static void AddSweepImpact(Node _, NSweepingBeamImpactVfx impact)
    {
        if (((CanvasItem?)NCombatRoom.Instance?.CombatVfxContainer ?? NGame.Instance) is not { } container)
        {
            impact.QueueFree();
            return;
        }
        impact.Position = container.GetGlobalTransform().AffineInverse() * impact.Position;
        container.AddChildSafely(impact);
    }

    private static IEnumerable<CodeInstruction> UseDamageViewport(IEnumerable<CodeInstruction> instructions) =>
        ReplaceCall(instructions, AccessTools.Method(typeof(Node), nameof(Node.GetViewport)), nameof(DamageViewport));

    private static Viewport DamageViewport(Node root) =>
        (Viewport?)SimArenaLayout.GameViewport ?? root.GetViewport();

    private static bool WarpReactionMouse(Vector2 ____centerPosition)
    {
        if (SimArenaLayout.Instance is not { } arena) return true;
        arena.WarpMouse(____centerPosition);
        return false;
    }

    private static IEnumerable<CodeInstruction> ReplaceCall(IEnumerable<CodeInstruction> instructions,
        MethodInfo original, string replacement)
    {
        var code = instructions.ToList();
        var calls = code.Where(instruction => instruction.Calls(original)).ToArray();
        if (calls.Length == 0)
            throw new InvalidOperationException($"Arena patch could not find {original.DeclaringType?.Name}.{original.Name}");
        var substitute = AccessTools.Method(typeof(SimArenaPatches), replacement);
        foreach (var call in calls)
        {
            call.opcode = System.Reflection.Emit.OpCodes.Call;
            call.operand = substitute;
        }
        return code;
    }
}
