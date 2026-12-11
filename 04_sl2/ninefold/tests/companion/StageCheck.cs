using System;
using System.Text.Json.Nodes;
using Godot;
using Ninefold.Sim;

public sealed partial class StageCheck : Node
{
    private static void Require(bool value, string message)
    {
        if (!value) throw new InvalidOperationException(message);
    }

    public override async void _Ready()
    {
        try
        {
            Run();
            await ToSignal(GetTree().CreateTimer(0.4), SceneTreeTimer.SignalName.Timeout);
            GD.Print("Companion drag, audio replay, generation, mute and cleanup passed");
            GetTree().Quit();
        }
        catch (Exception error)
        {
            GD.PrintErr(error);
            GetTree().Quit(1);
        }
    }

    private void Run()
    {
        var stage = new SimCompanionStage();
        var viewport = new SubViewport { Size = new Vector2I(1600, 900) };
        AddChild(viewport);
        viewport.AddChild(stage);
        bool muted = false;
        stage.Build(null, value => muted = value, OS.GetCmdlineUserArgs()[0]);
        string id = new string('a', 64);
        var audio = new JsonObject {["seq"]=1L, ["generation"]=0L, ["cacheId"]=id, ["format"]="wav"};
        var payload = new JsonObject {["packId"]="whale_musume", ["emotion"]="proud", ["speech"]="格挡这次够啦！", ["generation"]=0L, ["audio"]=audio};
        stage.Snapshot("first", payload);
        var player = stage.GetChild<AudioStreamPlayer>(3);
        var portrait = stage.GetChild<TextureRect>(0);
        var first = player.Stream;
        Require(stage.Visible && player.Playing && first != null && portrait.Texture != null, "Missing initial portrait or audio");
        stage.Snapshot("first", payload);
        Require(ReferenceEquals(first, player.Stream), "Repeated audio was reloaded");
        using var press = new InputEventMouseButton {ButtonIndex=MouseButton.Left, Pressed=true, Position=stage.Position + new Vector2(80,100)};
        Require(stage.Handle(press) && stage.Dragging, "Portrait press did not capture");
        using var move = new InputEventMouseMotion {Position=new Vector2(220,300)};
        Require(stage.Handle(move) && stage.Position.X < 250, "Drag across divider lost capture");
        using var release = new InputEventMouseButton {ButtonIndex=MouseButton.Left, Pressed=false, Position=Vector2.Zero};
        Require(stage.Handle(release) && !stage.Dragging, "Release outside stage lost capture");
        press.Position=stage.Position+new Vector2(80,100);
        press.ButtonIndex=MouseButton.WheelUp;
        Require(stage.Handle(press) && portrait.Size.Y > 260 && stage.Scale.X == 1, "Wheel zoom failed");
        press.ButtonIndex=MouseButton.Left;
        press.DoubleClick=true;
        Require(stage.Handle(press) && portrait.Size.Y == 260, "Double click reset failed");
        var bar = stage.GetChild<HBoxContainer>(2);
        var volBar = stage.GetChild<HBoxContainer>(5);
        Require(player.VolumeDb > 5f, "Default voice gain missing");
        float beforeVol = player.VolumeDb;
        volBar.GetChild<Button>(2).EmitSignal(Button.SignalName.Pressed);
        Require(player.VolumeDb > beforeVol, "Volume + failed");
        float raisedVol = player.VolumeDb;
        volBar.GetChild<Button>(0).EmitSignal(Button.SignalName.Pressed);
        Require(player.VolumeDb < raisedVol, "Volume - failed");
        volBar.GetChild<Button>(2).EmitSignal(Button.SignalName.Pressed);
        bar.GetChild<Button>(4).EmitSignal(Button.SignalName.Pressed);
        Require(portrait.Size.Y > 260, "+ failed");
        bar.GetChild<Button>(3).EmitSignal(Button.SignalName.Pressed);
        Require(Mathf.IsEqualApprox(portrait.Size.Y, 260), "- failed");
        press.DoubleClick = false;
        press.Position = stage.GetChild<Label>(4).GetGlobalRect().GetCenter();
        Require(stage.Handle(press), "Resize handle missed");
        move.Position = press.Position + new Vector2(100, 100);
        Require(stage.Handle(move) && portrait.Size.Y > 350 && stage.Handle(release), "Resize capture failed");
        var restored = new SimCompanionStage();
        viewport.AddChild(restored);
        restored.Build(null, _ => {}, OS.GetCmdlineUserArgs()[0]);
        Require(Mathf.IsEqualApprox(restored.GetChild<TextureRect>(0).Size.Y, portrait.Size.Y), "Zoom was not restored");
        Require(Mathf.IsEqualApprox(restored.GetChild<AudioStreamPlayer>(3).VolumeDb, player.VolumeDb), "Volume was not restored");
        restored.Free();
        bar.GetChild<Button>(2).EmitSignal(Button.SignalName.Pressed);
        var feet = stage.Position.Y + portrait.Size.Y;
        var bubble = stage.GetChild<Label>(1);
        var shortTop = bubble.GlobalPosition.Y;
        Require(portrait.Size.X < portrait.Size.Y && portrait.PivotOffset == new Vector2(portrait.Size.X/2, portrait.Size.Y), "Portrait aspect or pivot");
        payload["notice"] = new string('鲸', 120);
        stage.Snapshot("first", payload);
        Require(bubble.Size.Y > 50 && bubble.GlobalPosition.Y < shortTop && stage.Position.Y + portrait.Size.Y == feet, $"Bubble height {bubble.Size.Y}, top {bubble.GlobalPosition.Y}, short {shortTop}, feet {feet} now {stage.Position.Y + portrait.Size.Y}");
        Require(bubble.GlobalPosition.Y >= 0 && ((StyleBoxFlat)bubble.GetThemeStylebox("normal")).BgColor == new Color("#fffffffa"), "Bubble bounds or background");
        press.DoubleClick = false;
        press.Position = stage.Position + new Vector2(60,70);
        Require(stage.Handle(press), "Bottom drag");
        move.Position = new Vector2(220,9999);
        stage.Handle(move);
        stage.Handle(release);
        Require(Mathf.IsEqualApprox(stage.Position.Y + portrait.Size.Y, stage.GetViewportRect().Size.Y), "Bottom edge unreachable");
        move.Position = stage.Position + new Vector2(60,70);
        stage.Handle(move);
        Require(bar.Visible && bar.Position.Y + bar.Size.Y * bar.Scale.Y <= portrait.Size.Y + 1, "Toolbar outside portrait");
        move.Position = Vector2.Zero;
        stage.Handle(move);
        Require(!bar.Visible, "Toolbar still visible outside portrait");
        payload.Remove("notice");
        stage.GetChild<HBoxContainer>(2).GetChild<Button>(0).EmitSignal(Button.SignalName.Pressed);
        Require(muted && !player.Playing && player.Stream == null, "Mute retained audio");
        stage.GetChild<HBoxContainer>(2).GetChild<Button>(0).EmitSignal(Button.SignalName.Pressed);
        stage.Snapshot("first",payload);
        Require(player.Stream == null, "Old generation replayed after mute");
        payload["generation"]=1L;
        audio["generation"]=1L;
        stage.Snapshot("first",payload);
        Require(player.Playing, "New generation did not play");
        payload["generation"]=2L;
        payload.Remove("audio");
        stage.Snapshot("first",payload);
        Require(player.Stream == null, "Generation boundary retained audio");
        stage.ClearStage();
        Require(!stage.Visible && portrait.Texture == null && player.Stream == null, "Reset retained assets");
        stage.Free();
    }
}
