using System.Collections.Generic;
using System.Reflection;
using System.Text.Json.Nodes;
using Godot;
using HarmonyLib;
using MegaCrit.Sts2.Core.Map;
using MegaCrit.Sts2.Core.Nodes.Screens.Map;

namespace Ninefold.Sim;

internal sealed partial class SimMapOverlay : Control
{
    private static readonly FieldInfo? MapPoints = AccessTools.Field(typeof(NMapScreen), "_mapPointDictionary");
    private static readonly Color Route = new("#34d399");
    private static readonly Color Candidate = new("#7dd3fc");
    private static readonly Color Badge = new("#132a27");
    private Dictionary<MapCoord, NMapPoint> _points = null!;
    private Font? _font;
    private JsonObject? _plan;
    private readonly List<MapCoord> _path = new();
    private readonly List<Marker> _alternatives = new();
    private Marker? _chosen;
    private sealed record Marker(MapCoord Coord, double? Score);

    internal static void Sync(ref SimMapOverlay? overlay, JsonObject? plan, Font? font)
    {
        if (!IsInstanceValid(overlay)) overlay = null;
        var map = NMapScreen.Instance;
        if (plan?["chosen"] is not JsonObject chosen || !IsInstanceValid(map) || !map!.IsOpen
            || !SimUiLocator.IsLive(map, map.GetViewport())
            || MapPoints?.GetValue(map) is not Dictionary<MapCoord, NMapPoint> points
            || !TryMarker(chosen, out var marker)
            || !points.TryGetValue(marker!.Coord, out var point) || !SimUiLocator.IsLive(point, map.GetViewport())
            || point.GetParent() is not CanvasItem parent || !IsInstanceValid(parent))
        {
            overlay?.Hide();
            return;
        }

        if (overlay != null && overlay.GetParent() != parent)
        {
            overlay.Hide();
            overlay.QueueFree();
            overlay = null;
        }
        if (overlay == null)
        {
            overlay = new SimMapOverlay
            {
                Name = "SimMapOverlay", MouseFilter = MouseFilterEnum.Ignore,
                FocusMode = FocusModeEnum.None, ZIndex = 20, _font = font,
            };
            overlay.SetAnchorsAndOffsetsPreset(LayoutPreset.FullRect);
            parent.AddChild(overlay);
        }
        overlay._points = points;
        if (!JsonNode.DeepEquals(overlay._plan, plan)) overlay.SetPlan(plan, marker);
        overlay.Show();
        overlay.QueueRedraw();
    }

    private void SetPlan(JsonObject plan, Marker chosen)
    {
        _plan = plan;
        _chosen = chosen;
        _path.Clear();
        _alternatives.Clear();
        if (plan["path"] is JsonArray path)
            foreach (var coord in path)
                if (coord is JsonArray { Count: 2 } pair
                    && pair[0] is JsonValue col && col.TryGetValue<int>(out int x)
                    && pair[1] is JsonValue row && row.TryGetValue<int>(out int y))
                    _path.Add(new MapCoord(x, y));
        if (plan["candidates"] is JsonArray candidates)
            foreach (var entry in candidates)
                if (entry is JsonObject candidate && TryMarker(candidate, out var marker)
                    && marker!.Coord != chosen.Coord)
                    _alternatives.Add(marker);
    }

    private static bool TryMarker(JsonObject data, out Marker? marker)
    {
        marker = SimHost.Number<int>(data, "col") is int col && SimHost.Number<int>(data, "row") is int row
            ? new Marker(new MapCoord(col, row), SimHost.Number<double>(data, "score")) : null;
        return marker != null;
    }

    private bool TryCenter(MapCoord coord, out Vector2 center)
    {
        center = Vector2.Zero;
        if (!_points.TryGetValue(coord, out var point) || !SimUiLocator.IsLive(point, GetViewport())
            || point.Point.coord != coord || point.GetParent() != GetParent())
            return false;
        center = point.Position + point.PivotOffset;
        return true;
    }

    public override void _Draw()
    {
        for (int index = 1; index < _path.Count; index++)
            if (TryCenter(_path[index - 1], out var from) && TryCenter(_path[index], out var to))
            {
                DrawLine(from, to, new Color(Route, 0.25f), 10, true);
                DrawDashedLine(from, to, Route, 4, 12, true, true);
            }
        foreach (var marker in _alternatives)
            if (TryCenter(marker.Coord, out var center))
            {
                DrawArc(center, 35, 0, Mathf.Tau, 48, Candidate, 3, true);
                if (marker.Score is double score) DrawBadge(center, Score(score), Candidate, 38);
            }
        if (_chosen == null || !TryCenter(_chosen.Coord, out var chosen)) return;
        DrawArc(chosen, 47, 0, Mathf.Tau, 64, new Color(Route, 0.28f), 12, true);
        DrawArc(chosen, 42, 0, Mathf.Tau, 64, Route, 5, true);
        DrawBadge(chosen, _chosen.Score is double value ? $"AI 推荐  {Score(value)}" : "AI 推荐", Route, 49);
    }

    private static string Score(double score) => System.FormattableString.Invariant($"{score:+0.##;-0.##;0}");

    private void DrawBadge(Vector2 center, string text, Color color, float offset)
    {
        if (!IsInstanceValid(_font)) return;
        const int size = 19;
        float width = _font!.GetStringSize(text, fontSize: size).X + 16;
        Vector2 position = center + new Vector2(-width / 2, offset);
        var box = new Rect2(position, new Vector2(width, 28));
        DrawRect(box, Badge);
        DrawRect(box, color, false, 1, true);
        DrawString(_font, position + new Vector2(8, 20), text, fontSize: size, modulate: color);
    }
}
