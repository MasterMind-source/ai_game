using System;

namespace SpireHost.Engine;

// The upstream encoder references these profiling calls. Ninefold does not run the upstream
// host profiler: keep its diagnostics disabled without importing its native thread CPU clock.
public static class HostProfile
{
    public static readonly bool On = false;
    public static string[] EncNames = Array.Empty<string>();

    public static void EncLapStart() { }
    public static void EncLap(int section) { }
}
