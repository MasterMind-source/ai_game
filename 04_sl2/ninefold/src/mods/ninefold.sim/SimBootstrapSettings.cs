using System;
using System.Collections.Generic;
using System.Linq;
using MegaCrit.Sts2.Core.Models;
using MegaCrit.Sts2.Core.Nodes.Debug;
using MegaCrit.Sts2.Core.Rooms;
using MegaCrit.Sts2.Core.Runs;

namespace Ninefold.Sim;

/// <summary>
/// Bootstrap settings for headless runs. In retail the generated
/// <c>IBootstrapSettingsSubtypes</c> registry is empty and its <c>Count</c> is a literal 0,
/// so this type is handed to <c>Bootstrapper.Settings</c> by patching
/// <c>BootstrapSettingsUtil.Get</c> instead of being registered.
///
/// Model lookups are lazy: mod initialisers run before the model database is populated,
/// so only raw strings are stored until <c>--bootstrap</c> actually reads a property.
/// </summary>
public sealed class SimBootstrapSettings : IBootstrapSettings
{
    /// <summary>Shared config; the bootstrapper news up its own instance, so state lives here.</summary>
    public static readonly Config Current = new();

    public static SimBootstrapSettings Instance => new();

    private static readonly string[] CharacterOrder =
    {
        "IRONCLAD", "SILENT", "REGENT", "NECROBINDER", "DEFECT", "FOOL",
    };

    public string? Seed => Current.Seed;
    public int Ascension => Current.Ascension;
    public RoomType RoomType => Current.RoomType;

    public CharacterModel Character => ResolveCharacter(Current.Character);

    public ActModel Act => ResolveAct(Current.Act);

    public EncounterModel Encounter =>
        Act.AllEncounters.FirstOrDefault(e => e.RoomType == Current.RoomType)
        ?? Act.AllEncounters.FirstOrDefault(e => e.RoomType == RoomType.Monster)
        ?? Act.AllEncounters.First();

    public EventModel Event => Act.AllEvents.First();

    /// <summary>Boss rooms need the act boss, everything else uses the default encounter.</summary>
    public RoomType BootstrapRoom => Current.RoomType;
    public bool SaveRunHistory => false;

    /// <summary>Lazy asset loading is what the retail bootstrap path disables; keep it on.</summary>
    public bool DoPreloading => true;

    public bool BootstrapInMultiplayer => false;
    public List<ModifierModel> Modifiers { get; } = new();
    public string? Language => MegaCrit.Sts2.Core.Localization.LocManager.Instance.Language == "zhs" ? null : "zhs";
    public GameMode GameMode => GameMode.Standard;
    public EncounterModel? ForcedBoss => null;

    /// <summary>Store raw choices; unknown values fall back instead of throwing.</summary>
    public static void Configure(string? character, string? act, string? room, int ascension, string? seed)
    {
        Current.Character = character;
        Current.Act = act;
        Current.Seed = string.IsNullOrWhiteSpace(seed) ? null : seed;
        Current.Ascension = Math.Clamp(ascension, 0, 10);
        Current.RoomType = Enum.TryParse(room, ignoreCase: true, out RoomType parsed) && Enum.IsDefined(parsed) ? parsed : RoomType.Unassigned;
    }

    public sealed class Config
    {
        public string? Character { get; set; }
        public string? Act { get; set; }
        public string? Seed { get; set; }
        public int Ascension { get; set; }
        public RoomType RoomType { get; set; } = RoomType.Unassigned;
    }

    private static CharacterModel ResolveCharacter(string? wanted)
    {
        IReadOnlyList<CharacterModel> all = ModelDb.AllCharacters.ToList();
        if (!string.IsNullOrWhiteSpace(wanted))
        {
            CharacterModel? exact = all.FirstOrDefault(c =>
                c.Id.Entry.Equals(wanted, StringComparison.OrdinalIgnoreCase) ||
                c.Id.ToString().Equals(wanted, StringComparison.OrdinalIgnoreCase));
            if (exact != null)
            {
                return exact;
            }

            if (int.TryParse(wanted, out int index) && index >= 0 && index < all.Count)
            {
                return all[index];
            }
        }

        foreach (string name in CharacterOrder)
        {
            CharacterModel? match = all.FirstOrDefault(c =>
                c.Id.Entry.Equals(name, StringComparison.OrdinalIgnoreCase));
            if (match != null)
            {
                return match;
            }
        }

        return all[0];
    }

    private static ActModel ResolveAct(string? wanted)
    {
        IReadOnlyList<ActModel> acts = ActModel.GetDefaultList();
        if (!string.IsNullOrWhiteSpace(wanted))
        {
            ActModel? exact = ModelDb.Acts.FirstOrDefault(a =>
                a.Id.Entry.Equals(wanted, StringComparison.OrdinalIgnoreCase) ||
                a.Id.ToString().Equals(wanted, StringComparison.OrdinalIgnoreCase));
            if (exact != null)
            {
                return exact;
            }

            if (int.TryParse(wanted, out int index) && index >= 0 && index < acts.Count)
            {
                return acts[index];
            }
        }

        return acts[0];
    }

    public System.Threading.Tasks.Task Setup(MegaCrit.Sts2.Core.Entities.Players.Player player)
    {
        return System.Threading.Tasks.Task.CompletedTask;
    }
}
