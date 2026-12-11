using System;
using System.Collections.Generic;
using System.Text.Json.Nodes;
using Godot;
using HarmonyLib;
using MegaCrit.Sts2.Core.Nodes.HoverTips;

namespace Ninefold.Sim;

internal static class SimViewerSceneProbe
{
    internal static JsonObject Run()
    {
        var tree = (SceneTree)Engine.GetMainLoop();
        var container = new SubViewportContainer { Size = new Vector2(1472, 828), Stretch = true };
        var viewport = new SubViewport
        {
            Name = "GameViewport", Size2DOverride = new Vector2I(1920, 1080),
            Size2DOverrideStretch = true,
        };
        var overlay = new SimActionOverlay { Position = new Vector2(10, 25) };
        var layer = new CanvasLayer { Offset = new Vector2(50, 60), Scale = new Vector2(2, 3) };
        var target = new Control { Position = new Vector2(20, 15), Size = new Vector2(40, 30) };
        var outerOwner = new Control();
        var innerTip = new NHoverTipSet();
        var outerTip = new NHoverTipSet();
        var tips = (Dictionary<Control, NHoverTipSet>)AccessTools.Field(
            typeof(NHoverTipSet), "_activeHoverTips").GetValue(null)!;

        tree.Root.AddChild(container);
        tree.Root.AddChild(outerOwner);
        try
        {
            container.AddChild(viewport);
            viewport.AddChild(layer);
            layer.AddChild(target);
            viewport.AddChild(overlay);
            viewport.AddChild(innerTip);
            tree.Root.AddChild(outerTip);
            Require(overlay.MouseFilter == Control.MouseFilterEnum.Ignore
                && overlay.FocusMode == Control.FocusModeEnum.None, "Overlay captures input");
            overlay.UpdatePreview(new JsonObject(), cleanTooltips: false);
            var corners = new Vector2[5];
            Vector2[] expected = { new(80, 80), new(160, 80), new(160, 170), new(80, 170), new(80, 80) };
            foreach (var size in new[] { new Vector2(1472, 828), new Vector2(1920, 1080) })
            {
                container.Size = size;
                Require(overlay.TryOutline(target, corners), "Target outline missing");
                for (int i = 0; i < expected.Length; i++)
                    Require(corners[i].IsEqualApprox(expected[i]), $"Unexpected corner {i}: {corners[i]}");
            }
            Require(!overlay.TryOutline(outerOwner, corners), "Cross-viewport target accepted");
            target.Hide();
            Require(!overlay.TryOutline(target, corners), "Hidden target accepted");
            tips.Add(target, innerTip);
            tips.Add(outerOwner, outerTip);
            // Set deterministic sweep times. A hidden owner can still have a visible orphaned tip.
            overlay.SweepTooltips(100);
            overlay.SweepTooltips(1099);
            Require(tips.ContainsKey(target), "Tooltip removed before timeout");
            overlay.SweepTooltips(1199);
            Require(!tips.ContainsKey(target) && innerTip.IsQueuedForDeletion(), "Owner tooltip did not expire");
            Require(tips.ContainsKey(outerOwner), "Unrelated owner tooltip removed");

            target.Show();
            target.QueueFree();
            Require(!overlay.TryOutline(target, corners), "Queued target accepted");
            overlay.UpdatePreview(null, cleanTooltips: false);
            Require(!overlay.Visible, "Cleared preview remains visible");
            viewport.RemoveChild(overlay);
            Require(!overlay.IsInsideTree(), "Overlay did not detach");
            return SimProtocol.Done();
        }
        finally
        {
            NHoverTipSet.Remove(target);
            NHoverTipSet.Remove(outerOwner);
            if (overlay.GetParent() == null) overlay.Free();
            outerOwner.QueueFree();
            container.QueueFree();
        }
    }

    private static void Require(bool condition, string message)
    {
        if (!condition) throw new InvalidOperationException(message);
    }
}
