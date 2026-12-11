using Godot;
using System.Buffers.Binary;
using System;
using System.IO;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;

namespace Ninefold.Sim;

internal sealed partial class SimCompanionStage : Control
{
    private readonly TextureRect _portrait = new() { Size = new(220, 270),
        ExpandMode = TextureRect.ExpandModeEnum.IgnoreSize, StretchMode = TextureRect.StretchModeEnum.KeepAspectCentered };
    private readonly Label _bubble = new() { AutowrapMode = TextServer.AutowrapMode.WordSmart };
    private readonly Label _handle = new() { Text = "↘", HorizontalAlignment = HorizontalAlignment.Center, MouseFilter = MouseFilterEnum.Ignore };
    private bool _resizing;
    private float _initialZoom;
    private string SettingsPath => Path.Combine(_data, "companion_zoom.cfg");
    private readonly AudioStreamPlayer _player = new();
    private readonly HBoxContainer _bar = new() { Visible = false, Modulate = new Color(1, 1, 1, 0.85f) };
    private readonly HBoxContainer _volumeBar = new() { Visible = false, Modulate = new Color(1, 1, 1, 0.88f) };
    private readonly Label _volumeLabel = new() { Text = "180%", HorizontalAlignment = HorizontalAlignment.Center, CustomMinimumSize = new(46, 0) };
    private JsonObject? _states, _animations;
    private string? _pack, _session, _frame;
    private string _emotion = "idle";
    private long _generation = -1, _seq = -1;
    private bool _muted, _collapsed;
    private long _blockedGeneration = -1;
    internal bool Dragging { get; private set; }
    private Vector2 _offset;
    private Tween? _motion;
    private static Vector2 _saved = new(1260, 510);
    private float _zoom = 1;
    private float _volumePercent = 180f;
    private string _data = Path.GetFullPath(Path.Combine(Path.GetDirectoryName(OS.GetExecutablePath())!, "../../..", "data"));

    internal void Build(Font? font, Action<bool> mute, string? dataDirectory = null)
    {
        if (dataDirectory != null) _data = dataDirectory;
        MouseFilter = MouseFilterEnum.Ignore;
        _portrait.MouseFilter = _bubble.MouseFilter = MouseFilterEnum.Ignore;
        AddChild(_portrait); AddChild(_bubble); AddChild(_bar); AddChild(_player); AddChild(_handle); AddChild(_volumeBar);
        _handle.AddThemeStyleboxOverride("normal", new StyleBoxFlat { BgColor = new Color("#14314cef") });
        if (font != null) {
            _bubble.AddThemeFontOverride("font", font);
            _handle.AddThemeFontOverride("font", font);
            _volumeLabel.AddThemeFontOverride("font", font);
        }
        var style = new StyleBoxFlat { BgColor = new Color("#fffffffa"), BorderColor = new Color("#cbd5e1"),
            ContentMarginLeft = 8, ContentMarginRight = 8, ContentMarginTop = 5, ContentMarginBottom = 5 };
        style.SetBorderWidthAll(1);
        _bubble.AddThemeColorOverride("font_color", new Color("#1e293b"));
        style.SetCornerRadiusAll(9);
        _bubble.AddThemeStyleboxOverride("normal", style);
        foreach (string caption in new[]{"静音", "隐藏", "复位", "-", "+"})
        {
            var button = new Button {Text = caption};
            if (font != null) button.AddThemeFontOverride("font", font);
            _bar.AddChild(button);
            button.Pressed += () => {
                if (caption is "-" or "+") SetZoom(_zoom + (caption == "+" ? 0.1f : -0.1f), true);
                if (caption == "复位") ResetPosition();
                if (caption == "静音") { _muted = !_muted; mute(_muted); InvalidateAudio(); button.Text = _muted ? "开声" : "静音"; }
                if (caption == "隐藏") { _collapsed = !_collapsed; _portrait.Visible = !_collapsed; LayoutStage(); button.Text = _collapsed ? "显示" : "隐藏"; }
            };
        }
        var volDown = new Button { Text = "声-" };
        var volUp = new Button { Text = "声+" };
        if (font != null) { volDown.AddThemeFontOverride("font", font); volUp.AddThemeFontOverride("font", font); }
        volDown.Pressed += () => SetVolume(_volumePercent - 20f, true);
        volUp.Pressed += () => SetVolume(_volumePercent + 20f, true);
        var volBadge = new StyleBoxFlat { BgColor = new Color("#14314cef"), ContentMarginLeft = 6, ContentMarginRight = 6, ContentMarginTop = 2, ContentMarginBottom = 2 };
        volBadge.SetCornerRadiusAll(5);
        _volumeLabel.AddThemeStyleboxOverride("normal", volBadge);
        _volumeLabel.AddThemeColorOverride("font_color", new Color("#f1f5f9"));
        _volumeBar.AddChild(volDown); _volumeBar.AddChild(_volumeLabel); _volumeBar.AddChild(volUp);
        _player.Finished += () => { StopAudio(); Frame(_emotion); };
        Position = _saved;
        LoadSettings();
        SetZoom(_zoom, false);
        SetVolume(_volumePercent, false);
        Hide();
    }

    private static string? SafeFile(string directory, string file, int max)
    {
        if (!Regex.IsMatch(file, @"\A[a-zA-Z0-9_-]+\.(png|webp|json|wav)\z")) return null;
        string path = Path.Combine(directory, file);
        if (!File.Exists(path)) return null;
        for (string? p = path; p != null; p = Path.GetDirectoryName(p))
            if ((File.GetAttributes(p) & System.IO.FileAttributes.ReparsePoint) != 0) return null;
        return new FileInfo(path).Length <= max ? path : null;
    }

    private void Frame(string state)
    {
        if (_states == null || _pack == null) return;
        if (state == "talking" && _emotion != "idle") state = _emotion;
        var name = _states[state]?.GetValue<string>() ?? "idle.png";
        if (_animations?[state] is JsonArray frames && frames.Count is > 0 and <= 24)
            name = frames[(int)((Time.GetTicksMsec() / 160) % (ulong)frames.Count)]?.GetValue<string>() ?? name;
        if (name == _frame) return;
        string dir = Path.Combine(_data, "companions", _pack);
        string? file = SafeFile(dir, name, 4 << 20) ?? SafeFile(dir, "idle.png", 4 << 20);
        if (file == null) return;
        // The pack builder always emits PNG. Bound decoded dimensions before invoking Godot.
        byte[] raw = File.ReadAllBytes(file);
        if (raw.Length < 33 || !raw.AsSpan(1, 3).SequenceEqual("PNG"u8)) return;
        uint width = BinaryPrimitives.ReadUInt32BigEndian(raw.AsSpan(16));
        uint height = BinaryPrimitives.ReadUInt32BigEndian(raw.AsSpan(20));
        if (width == 0 || height == 0 || (ulong)width * height > 6 * 1024 * 1024) return;
        using var image = new Image();
        if (image.LoadPngFromBuffer(raw) != Error.Ok) return;
        if (image == null || image.IsEmpty() || image.GetSize().X * (long)image.GetSize().Y > 6*1024*1024) return;
        var old = _portrait.Texture;
        _portrait.Texture = ImageTexture.CreateFromImage(image);
        old?.Dispose(); _frame = name;
    }

    internal void Snapshot(string? session, JsonObject? data)
    {
        if (session != _session || data == null)
        {
            ClearStage();
            _session = session;
            if (data != null) { LoadSettings(); SetVolume(_volumePercent, false); }
        }
        if (data == null) return;
        try {
            string pack = data["packId"]!.GetValue<string>();
            if (!Regex.IsMatch(pack, @"\A[a-z][a-z0-9_]{0,31}\z")) { ClearStage(); return; }
            if (_pack != pack) {
                string? file = SafeFile(Path.Combine(_data,"companions",pack),"manifest.json",65536);
                if (file == null) return;
                var manifest = JsonNode.Parse(File.ReadAllText(file));
                _states = manifest?["states"] as JsonObject;
                _animations = manifest?["animations"] as JsonObject;
                _frame = null; _pack = pack;
                _motion = CreateTween().SetLoops();
                _motion.TweenProperty(_portrait, "rotation", 0.018f, 1.3);
                _motion.TweenProperty(_portrait, "rotation", -0.018f, 1.3);
            }
            long gen = data["generation"]!.GetValue<long>();
            if (gen < _generation) return;
            if (gen != _generation)
            {
                StopAudio();
                _muted = data["muted"]?.GetValue<bool>() == true;
                _bar.GetChild<Button>(0).Text = _muted ? "开声" : "静音";
                _generation = gen;
                _seq = -1;
            }
            _emotion = data["emotion"]?.GetValue<string>() ?? "idle";
            if (_states?[_emotion] == null) _emotion = "idle";
            if (data["state"]?.GetValue<string>() is "victory" or "defeat" or "thinking")
                _emotion = data["state"]!.GetValue<string>();
            _bubble.Text = data["speech"]?.GetValue<string>() ?? "";
            if (data["notice"]?.GetValue<string>() is string notice && notice.Length > 0)
                _bubble.Text += "\n" + notice;
            Frame(Dragging ? "drag" : _emotion);
            LayoutStage();
            Show();
            if (data["audio"] is JsonObject audio && audio["generation"]?.GetValue<long>() == gen &&
                audio["seq"]!.GetValue<long>() > _seq) {
                _seq = audio["seq"]!.GetValue<long>();
                string id = audio["cacheId"]!.GetValue<string>();
                if (gen > _blockedGeneration && !_muted && data["muted"]?.GetValue<bool>() != true && audio["format"]?.GetValue<string>() == "wav" && Regex.IsMatch(id, @"\A[a-f0-9]{64}\z")) {
                    var file = SafeFile(Path.Combine(_data,"voice_cache"),id+".wav",4 << 20);
                    if (file != null) {
                        byte[] bytes = File.ReadAllBytes(file);
                        if (ValidPcm(bytes)) {
                            var stream = AudioStreamWav.LoadFromBuffer(bytes);
                            if (stream != null && stream.GetLength() is > 0 and <= 20) {
                                StopAudio(); _player.Stream = stream; _player.Play();
                            } else stream?.Dispose();
                        }
                    }
                }
            }
            Frame(Dragging ? "drag" : _player.Playing ? "talking" : _emotion);
        } catch (Exception) { ClearStage(); }
    }

    private static bool ValidPcm(byte[] raw)
    {
        if (raw.Length < 46 || !raw.AsSpan(0, 4).SequenceEqual("RIFF"u8) ||
            !raw.AsSpan(8, 8).SequenceEqual("WAVEfmt "u8) || !raw.AsSpan(36, 4).SequenceEqual("data"u8)) return false;
        int channels = BitConverter.ToUInt16(raw, 22);
        int rate = BitConverter.ToInt32(raw, 24);
        int bytes = raw.Length - 44;
        return BitConverter.ToInt32(raw, 4) == raw.Length - 8 && BitConverter.ToInt32(raw, 16) == 16 &&
            BitConverter.ToUInt16(raw, 20) == 1 && channels is 1 or 2 && rate is >= 8000 and <= 48000 &&
            BitConverter.ToUInt16(raw, 34) == 16 && BitConverter.ToInt32(raw, 40) == bytes &&
            bytes % (2 * channels) == 0 && bytes <= rate * channels * 2 * 20;
    }

    internal void InvalidateAudio() { _blockedGeneration = _generation; StopAudio(); }

    private void LayoutStage()
    {
        float height = 260 * _zoom;
        var texture = _portrait.Texture;
        float width = height * (texture == null ? 220f / 270 : texture.GetWidth() / (float)texture.GetHeight());
        _portrait.Size = Size = new(width, height);
        _portrait.PivotOffset = new(width / 2, height);
        Position = _saved = Position.Clamp(Vector2.Zero, (GetViewportRect().Size - Size).Max(Vector2.Zero));
        _bubble.Visible = !_collapsed && !string.IsNullOrWhiteSpace(_bubble.Text);
        _bubble.Size = new(Math.Min(GetViewportRect().Size.X, Math.Max(width, 200)), 0);
        _bubble.Position = new(Mathf.Clamp((width - _bubble.Size.X) / 2, -Position.X,
            GetViewportRect().Size.X - Position.X - _bubble.Size.X), Math.Max(-Position.Y, -_bubble.Size.Y - 3));
        _handle.Size = new(20, 20);
        _handle.Position = Size - _handle.Size;
        _bar.Scale = Vector2.One * Math.Min(1f, (width - 22) / Math.Max(1, _bar.GetCombinedMinimumSize().X));
        _bar.Position = new(0, height - _bar.Size.Y * _bar.Scale.Y);
        _volumeBar.Scale = Vector2.One * Math.Min(1f, (width - 22) / Math.Max(1, _volumeBar.GetCombinedMinimumSize().X));
        _volumeBar.Position = new(0, Math.Max(0, _bar.Position.Y - _volumeBar.GetCombinedMinimumSize().Y * _volumeBar.Scale.Y - 3));
        UpdateHover(GetGlobalMousePosition());
    }

    private void UpdateHover(Vector2 point)
    {
        _bar.Visible = _collapsed || GetGlobalRect().HasPoint(point) || Dragging;
        _volumeBar.Visible = !_collapsed && _bar.Visible;
        _handle.Visible = !_collapsed && _bar.Visible;
    }

    public override void _Process(double delta)
    {
        if (Visible) UpdateHover(GetGlobalMousePosition());
    }

    private void LoadSettings()
    {
        using var settings = new ConfigFile();
        if (File.Exists(SettingsPath) && settings.Load(SettingsPath) == Error.Ok)
        {
            _zoom = settings.GetValue("portrait", "zoom", 1f).AsSingle();
            _volumePercent = settings.GetValue("audio", "volume_percent", 180f).AsSingle();
        }
    }

    private void SaveSettings()
    {
        using var settings = new ConfigFile();
        if (File.Exists(SettingsPath)) settings.Load(SettingsPath);
        settings.SetValue("portrait", "zoom", _zoom);
        settings.SetValue("audio", "volume_percent", _volumePercent);
        settings.Save(SettingsPath);
    }

    private static float PercentToDb(float percent)
    {
        if (percent <= 0f) return -80f;
        if (percent <= 100f) return Mathf.LinearToDb(percent / 100f);
        return Mathf.Clamp((percent - 100f) / 200f * 18f, 0f, 18f);
    }

    private void SetVolume(float percent, bool persist)
    {
        _volumePercent = Mathf.Clamp(Mathf.Round(percent), 0f, 300f);
        _player.VolumeDb = PercentToDb(_volumePercent);
        _volumeLabel.Text = $"{(int)_volumePercent}%";
        if (persist) SaveSettings();
    }

    private void SetZoom(float zoom, bool persist)
    {
        _zoom = Mathf.Clamp(zoom, 0.5f, 2.5f);
        LayoutStage();
        if (persist) SaveSettings();
    }

    internal bool Handle(InputEventMouse mouse)
    {
        UpdateHover(mouse.Position);
        if (!IsVisibleInTree() || _collapsed) return false;
        if (Dragging && mouse is InputEventMouseMotion) {
            if (_resizing) {
                Vector2 delta = mouse.Position - _offset;
                SetZoom(_initialZoom + (delta.X + delta.Y) / 520f, false);
                return true;
            }
            Position = _saved = (mouse.Position - _offset).Clamp(Vector2.Zero,(GetViewportRect().Size - Size * Scale).Max(Vector2.Zero));
            LayoutStage();
            return true;
        }
        if (mouse is not InputEventMouseButton b) return false;
        if (Dragging && !b.Pressed && b.ButtonIndex == MouseButton.Left) { CancelDrag(); return true; }
        if (b.Pressed && b.ButtonIndex == MouseButton.Left && _handle.GetGlobalRect().HasPoint(mouse.Position)) {
            Dragging = _resizing = true; _initialZoom = _zoom; _offset = mouse.Position;
            return true;
        }
        if (OverBar(mouse.Position)) return false;
        if (!_portrait.GetGlobalRect().HasPoint(mouse.Position) || !b.Pressed) return false;
        if (b.ButtonIndex == MouseButton.Left) {
            if (b.DoubleClick) ResetPosition();
            else { Dragging = true; _offset = mouse.Position - Position; Frame("drag"); }
        } else if (b.ButtonIndex is MouseButton.WheelDown or MouseButton.WheelUp) {
            SetZoom(_zoom + (b.ButtonIndex == MouseButton.WheelUp ? 0.1f : -0.1f), true);
        } else return false;
        return true;
    }

    internal bool OverBar(Vector2 point) => Visible && ((_bar.Visible && _bar.GetGlobalRect().HasPoint(point)) || (_volumeBar.Visible && _volumeBar.GetGlobalRect().HasPoint(point)));
    internal void CancelDrag() { if (_resizing) SetZoom(_zoom, true); Dragging = _resizing = false; }
    private void ResetPosition() { CancelDrag(); Position = _saved = new(1260,510); SetZoom(1, true); }
    internal void StopAudio() { _player.Stop(); var stream = _player.Stream; _player.Stream = null; stream?.Dispose(); }
    internal void ClearStage() {
        CancelDrag(); StopAudio(); Hide(); _motion?.Kill(); _motion?.Dispose(); _motion=null;
        var texture = _portrait.Texture; _portrait.Texture=null; texture?.Dispose();
        _pack = _frame = null; _states = _animations = null; _generation = _seq = _blockedGeneration = -1;
    }
}
