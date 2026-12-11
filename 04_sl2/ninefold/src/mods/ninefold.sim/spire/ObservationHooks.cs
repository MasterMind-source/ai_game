using System;
using System.Collections.Generic;
using System.Reflection;
using HarmonyLib;
using MegaCrit.Sts2.Core.Combat;
using MegaCrit.Sts2.Core.Entities.Creatures;
using MegaCrit.Sts2.Core.Entities.Players;
using MegaCrit.Sts2.Core.Models;
using MegaCrit.Sts2.Core.Runs;
using SpireHost.Driver;

namespace Ninefold.Sim.Spire;

public static class IntentTracker
{
    private static readonly List<Creature> _acted = new List<Creature>(8);
    private static CombatState? _state;
    private static int _round = -1;

    public static void Reset()
    {
        _acted.Clear();
        _state = null;
        _round = -1;
    }

    public static void Install(Harmony h)
    {
        MethodInfo target = AccessTools.Method(typeof(Creature), nameof(Creature.TakeTurn))
            ?? throw new MissingMethodException("Creature.TakeTurn");
        h.Patch(target, prefix: new HarmonyMethod(typeof(IntentTracker).GetMethod(nameof(TakeTurnPrefix), BindingFlags.NonPublic | BindingFlags.Static)));
    }

    private static void TakeTurnPrefix(Creature __instance)
    {
        if (__instance.CombatState is not CombatState cs)
        {
            return;
        }
        if (!ReferenceEquals(cs, _state) || cs.RoundNumber != _round)
        {
            _acted.Clear();
            _state = cs;
            _round = cs.RoundNumber;
        }
        _acted.Add(__instance);
    }

    public static bool IntentPerformed(Creature creature)
    {
        if (_state == null || !ReferenceEquals(creature.CombatState, _state) || _state.CurrentSide != CombatSide.Enemy || _state.RoundNumber != _round)
        {
            return false;
        }
        for (int i = 0; i < _acted.Count; i++)
        {
            if (ReferenceEquals(_acted[i], creature))
            {
                return true;
            }
        }
        return false;
    }
}

/// <summary>
/// Isolates throwaway upgrade/enchant preview clones created by <see cref="SpireHost.Obs.Encoding.ObsEncoder"/> so
/// <see cref="CardModel.DeepCloneFields"/> never invokes copied live UI delegates (e.g. NCard.OnEnchantmentChanged /
/// OnAfflictionChanged / CombatStateTracker). Ported from Modelib.SpireNet SpireNetInstrumentation.
/// </summary>
public static class PreviewCloneGuard
{
    private static readonly FieldInfo[] CardDelegateFields = DiscoverCardDelegateFields();
    [ThreadStatic] private static bool _active;
    [ThreadStatic] private static HashSet<CardModel>? _liveCards;

    public static void Install(Harmony h)
    {
        MethodInfo? target = AccessTools.Method(typeof(CardModel), "DeepCloneFields");
        if (target == null)
        {
            throw new MissingMethodException("CardModel.DeepCloneFields");
        }
        h.Patch(target, prefix: new HarmonyMethod(typeof(PreviewCloneGuard).GetMethod(nameof(BeforeDeepCloneFields), BindingFlags.NonPublic | BindingFlags.Static)));
    }

    public readonly struct Scope : IDisposable
    {
        private readonly bool _prevActive;
        private readonly HashSet<CardModel>? _prevLive;

        public Scope(HashSet<CardModel> liveCards)
        {
            _prevActive = _active;
            _prevLive = _liveCards;
            _active = true;
            _liveCards = liveCards;
        }

        public void Dispose()
        {
            _active = _prevActive;
            _liveCards = _prevLive;
        }
    }

    public static Scope Enter(Decision d)
    {
        HashSet<CardModel> live = new HashSet<CardModel>(ReferenceEqualityComparer.Instance);
        RunState? run = d.Episode?.Run;
        if (run != null)
        {
            for (int i = 0; i < run.Players.Count; i++)
            {
                Player p = run.Players[i];
                if (p.Deck != null)
                {
                    foreach (CardModel c in p.Deck.Cards) live.Add(c);
                }
                if (p.PlayerCombatState != null)
                {
                    foreach (CardModel c in p.PlayerCombatState.AllCards) live.Add(c);
                }
            }
        }
        return new Scope(live);
    }

    private static FieldInfo[] DiscoverCardDelegateFields()
    {
        List<FieldInfo> list = new List<FieldInfo>();
        Type? cur = typeof(CardModel);
        while (cur != null && cur != typeof(object))
        {
            foreach (FieldInfo fi in cur.GetFields(BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.DeclaredOnly))
            {
                if (typeof(MulticastDelegate).IsAssignableFrom(fi.FieldType))
                {
                    list.Add(fi);
                }
            }
            cur = cur.BaseType;
        }
        return list.ToArray();
    }

    private static void BeforeDeepCloneFields(CardModel __instance)
    {
        if (!_active || (_liveCards != null && _liveCards.Contains(__instance)))
        {
            return;
        }
        for (int i = 0; i < CardDelegateFields.Length; i++)
        {
            CardDelegateFields[i].SetValue(__instance, null);
        }
    }
}

