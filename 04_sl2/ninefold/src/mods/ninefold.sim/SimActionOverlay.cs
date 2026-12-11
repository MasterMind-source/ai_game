using System;
using System.Collections.Generic;
using System.Reflection;
using System.Text.Json.Nodes;
using Godot;
using HarmonyLib;
using MegaCrit.Sts2.Core.Nodes.HoverTips;

namespace Ninefold.Sim;

internal sealed partial class SimActionOverlay : Control
{
    private static readonly Color SourceColor = new("#34d399");
    private static readonly Color TargetColor = new("#fb7185");
    private static readonly FieldInfo? ActiveTips = AccessTools.Field(typeof(NHoverTipSet), "_activeHoverTips");
    private readonly SimUiLocator _locator = new();
    private readonly Dictionary<Control, (NHoverTipSet Tip, ulong Since)> _tooltipOwners = new();
    private readonly List<Control> _expiredOwners = new();
    private ulong _lastMouseMotion;
    private ulong _nextTipSweep;
    private JsonObject? _preview;

    internal SimActionOverlay()
    {
        Name = "SimActionOverlay";
        MouseFilter = MouseFilterEnum.Ignore;
        FocusMode = FocusModeEnum.None;
        ZIndex = 100;
    }

    internal void UpdatePreview(JsonObject? preview, bool cleanTooltips)
    {
        _preview = preview;
        Visible = preview != null;
        if (cleanTooltips) SweepTooltips(Time.GetTicksMsec());
        else _tooltipOwners.Clear();
        QueueRedraw();
    }

    internal void MouseMoved() => _lastMouseMotion = Time.GetTicksMsec();

    internal void SweepTooltips(ulong now)
    {
        if (now < _nextTipSweep || ActiveTips?.GetValue(null) is not Dictionary<Control, NHoverTipSet> active)
            return;
        _nextTipSweep = now + 100;
        foreach (var (owner, tracked) in _tooltipOwners)
            if (!active.TryGetValue(owner, out var tip) || !ReferenceEquals(tip, tracked.Tip))
                _expiredOwners.Add(owner);
        foreach (Control owner in _expiredOwners) _tooltipOwners.Remove(owner);
        _expiredOwners.Clear();

        foreach (var (owner, tip) in active)
        {
            if (!IsInstanceValid(owner) || !owner.IsInsideTree() || owner.GetViewport() != GetViewport()
                || !SimUiLocator.IsLive(tip, GetViewport()))
                continue;
            if (!_tooltipOwners.TryGetValue(owner, out var tracked))
                _tooltipOwners.Add(owner, (tip, now));
            else if (now - Math.Max(tracked.Since, _lastMouseMotion) >= 1000)
                _expiredOwners.Add(owner);
        }
        foreach (Control owner in _expiredOwners)
        {
            NHoverTipSet.Remove(owner);
            _tooltipOwners.Remove(owner);
        }
        _expiredOwners.Clear();
    }

    internal bool TryOutline(Control target, Vector2[] points)
    {
        if (!SimUiLocator.IsLive(target, GetViewport()) || !SimUiLocator.IsLive(this, GetViewport())) return false;
        Transform2D transform = GetGlobalTransformWithCanvas().AffineInverse()
            * target.GetGlobalTransformWithCanvas();
        Vector2 size = target.Size;
        if (size.X <= 0 || size.Y <= 0) return false;
        points[0] = points[4] = transform * Vector2.Zero;
        points[1] = transform * new Vector2(size.X, 0);
        points[2] = transform * size;
        points[3] = transform * new Vector2(0, size.Y);
        return true;
    }

    public override void _Draw()
    {
        if (_preview == null) return;
        _locator.Resolve(_preview, GetViewport());
        Vector2? source = null, destination = null;
        var points = new Vector2[5];
        foreach (var (node, isTarget) in _locator.Targets)
        {
            if (!TryOutline(node, points)) continue;
            var color = isTarget ? TargetColor : SourceColor;
            DrawPolyline(points, new Color(color, 0.25f), 11, true);
            DrawPolyline(points, color, 3, true);
            Vector2 center = (points[0] + points[2]) / 2;
            if (isTarget) destination = center;
            else source = center;
        }
        if (source is Vector2 from && destination is Vector2 to)
        {
            DrawLine(from, to, new Color(TargetColor, 0.26f), 9, true);
            DrawDashedLine(from, to, TargetColor, 3, 12, true, true);
        }
    }

    public override void _ExitTree()
    {
        _preview = null;
        _locator.Targets.Clear();
        _tooltipOwners.Clear();
        _expiredOwners.Clear();
        _lastMouseMotion = _nextTipSweep = 0;
    }
}
