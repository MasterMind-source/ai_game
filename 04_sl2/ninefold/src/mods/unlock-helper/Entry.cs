using System;
using System.Collections.Generic;
using System.Reflection;
using HarmonyLib;
using MegaCrit.Sts2.Core.Entities.Cards;
using MegaCrit.Sts2.Core.Entities.Creatures;
using MegaCrit.Sts2.Core.Logging;
using MegaCrit.Sts2.Core.Models;
using MegaCrit.Sts2.Core.Modding;
using MegaCrit.Sts2.Core.Nodes.Debug;
using MegaCrit.Sts2.Core.ValueProps;

namespace Sts2Unlock;

/// <summary>
/// Local verification mod. Two independent proofs:
///  1. The modded flag reaches the dev-console gate, so all DebugOnly commands register.
///  2. A Harmony postfix on the damage-additive hook records every modified hit.
/// </summary>
[ModInitializer(nameof(Entry.Init))]
public static class Entry
{
    public static readonly List<string> DamageLog = new();

    public static void Init()
    {
        var harmony = new Harmony("local-re.sts2unlock");
        PatchConsoleGate(harmony);
        PatchDamageProbe(harmony);
        Log.Info("[Sts2Unlock] init done.", 0);
    }

    private static void PatchConsoleGate(Harmony harmony)
    {
        // NDevConsole builds its command table in _Ready from a local bool.
        MethodInfo? ready = AccessTools.Method(typeof(NDevConsole), "_Ready");
        if (ready is null)
        {
            Log.Warn("[Sts2Unlock] NDevConsole._Ready missing; console gate untouched.", 0);
            return;
        }

        harmony.Patch(ready, postfix: new HarmonyMethod(
            AccessTools.Method(typeof(Entry), nameof(ForceFullConsole))));
    }

    private static void ForceFullConsole(NDevConsole __instance)
    {
        // Replace the console that _Ready built with one that admits DebugOnly commands.
        FieldInfo? field = AccessTools.Field(typeof(NDevConsole), "_devConsole");
        if (field is null)
        {
            Log.Warn("[Sts2Unlock] _devConsole field missing.", 0);
            return;
        }

        field.SetValue(__instance, new MegaCrit.Sts2.Core.DevConsole.DevConsole(true));
        Log.Info("[Sts2Unlock] DevConsole rebuilt with debug commands.", 0);
    }

    private static void PatchDamageProbe(Harmony harmony)
    {
        MethodInfo? hook = AccessTools.Method(
            typeof(AbstractModel), nameof(AbstractModel.ModifyDamageAdditive));
        if (hook is null)
        {
            Log.Warn("[Sts2Unlock] ModifyDamageAdditive missing.", 0);
            return;
        }

        harmony.Patch(hook, postfix: new HarmonyMethod(
            AccessTools.Method(typeof(Entry), nameof(OnAdditive))));
    }

    private static void OnAdditive(Creature? target, decimal amount, ValueProp props,
        Creature? dealer, CardModel? cardSource, CardPlay? cardPlay, decimal __result)
    {
        if (__result == 0m)
        {
            return;
        }

        string line = $"{dealer?.Name ?? "?"} -> {target?.Name ?? "?"} {amount:+0.##;-0.##} ={__result:+0.##;-0.##} [{props}] card={cardSource?.Id.Entry ?? "-"}";
        DamageLog.Add(line);
        if (DamageLog.Count <= 200)
        {
            Log.Info("[Sts2Unlock][dmg] " + line, 0);
        }
    }
}
