using System.IO;
using System.Text.Json.Nodes;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Threading;

namespace Agy.AutoCadBridge.Ui;

/// <summary>What the panel needs from AutoCAD.</summary>
public interface IPanelHost
{
    /// <summary>Reason why no tool can start now, or null. Requests to AutoCAD start with Esc and would cancel a running command.</summary>
    string? BusyReason();

    /// <summary>Identity of the active drawing. A preview is only valid for the drawing it was made for.</summary>
    string DrawingKey();

    string DrawingName();

    /// <summary>Handle of the one selected object, or null.</summary>
    string? SelectedHandle();

    /// <summary>Path of the chosen manifest.json, or null.</summary>
    string? ChooseManifest();

    void OpenFolder(string path);
}

/// <summary>The panel: a list of actions, and one page per action with its form, buttons and result.</summary>
public sealed class ToolPanel : UserControl
{
    private readonly UiCatalog _catalog;
    private readonly IToolServer _server;
    private readonly IPanelHost _host;
    private readonly ScrollViewer _scroll = new() { VerticalScrollBarVisibility = ScrollBarVisibility.Auto, HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled };
    private readonly Dictionary<string, Dictionary<string, string>> _forms = [];  // remembered until AutoCAD closes; approvals are not
    private PanelTheme _theme;
    private string _group;

    private UiAction? _action;
    private StackPanel _result = new();
    private StackPanel _buttons = new();
    private Button? _apply;
    private (string Signature, JsonObject Args)? _preview;
    private ReleaseDraft? _draft;

    public ToolPanel(UiCatalog catalog, IToolServer server, IPanelHost host, PanelTheme theme)
    {
        (_catalog, _server, _host, _theme) = (catalog, server, host, theme);
        _group = catalog.Groups[0].Id;
        FontFamily = new FontFamily("Segoe UI");
        FontSize = 12.5;
        MinWidth = 300;
        Content = _scroll;
        ShowGroup(_group);
    }

    public bool IsRunning { get; private set; }

    /// <summary>Show the actions of a group. Ignored while a tool is running, so its result is not lost.</summary>
    public void ShowGroup(string id)
    {
        if (IsRunning)
            return;
        UiGroup group = _catalog.Groups.First(g => g.Id == id);
        (_group, _action, _preview, _apply, _draft) = (id, null, null, null, null);
        var page = NewPage();
        var tabs = new WrapPanel { Margin = new Thickness(0, 0, 0, 8) };
        foreach (UiGroup g in _catalog.Groups)
        {
            Button tab = MakeButton(g.Title, g.Id == id);
            tab.Margin = new Thickness(0, 0, 6, 6);
            AutomationProperties.SetName(tab, "Nhóm " + g.Title);
            tab.Click += (_, _) => ShowGroup(g.Id);
            tabs.Children.Add(tab);
        }
        page.Children.Add(tabs);
        page.Children.Add(Note(group.Hint));
        foreach (UiAction action in _catalog.Actions.Where(a => a.Group == id))
        {
            var text = new StackPanel();
            text.Children.Add(new TextBlock { Text = action.Title, FontWeight = FontWeights.SemiBold, Foreground = _theme.Text, TextWrapping = TextWrapping.Wrap });
            text.Children.Add(new TextBlock { Text = action.Help, Foreground = _theme.Muted, TextWrapping = TextWrapping.Wrap, FontSize = 11.5, Margin = new Thickness(0, 2, 0, 0) });
            var card = new Button
            {
                Content = text,
                HorizontalContentAlignment = HorizontalAlignment.Stretch,
                Padding = new Thickness(10, 8, 10, 8),
                Margin = new Thickness(0, 0, 0, 6),
                Template = FlatTemplate(),
                Background = _theme.Card,
                BorderBrush = action.Writes ? _theme.Accent : _theme.Border,
                BorderThickness = new Thickness(action.Writes ? 3 : 1, 1, 1, 1),
                Foreground = _theme.Text,
            };
            AutomationProperties.SetName(card, action.Title);
            card.Click += (_, _) => ShowAction(action.Id);
            page.Children.Add(card);
        }
        page.Children.Add(Note("Vạch xanh bên trái: thao tác có ghi. Bạn sẽ được xem trước hoặc phải xác nhận."));
    }

    public void SetTheme(PanelTheme theme)
    {
        if (ReferenceEquals(theme, _theme) || IsRunning)
            return;
        _theme = theme;
        if (_action is { } action)
            ShowAction(action.Id);
        else
            ShowGroup(_group);
    }

    public void ShowAction(string id)
    {
        if (IsRunning)
            return;
        UiAction action = _catalog.Actions.First(a => a.Id == id);
        (_action, _group, _preview, _apply, _draft) = (action, action.Group, null, null, null);
        (_result, _buttons) = (new StackPanel(), new StackPanel { Margin = new Thickness(0, 8, 0, 0) });
        StackPanel page = NewPage();
        Button back = MakeButton("← Quay lại", false);
        back.HorizontalAlignment = HorizontalAlignment.Left;
        back.Click += (_, _) => ShowGroup(action.Group);
        page.Children.Add(back);
        page.Children.Add(new TextBlock { Text = action.Title, FontSize = 16, FontWeight = FontWeights.SemiBold, Foreground = _theme.Text, TextWrapping = TextWrapping.Wrap, Margin = new Thickness(0, 8, 0, 2) });
        page.Children.Add(Note(action.Help));
        if (action.Kind == "approve")
        {
            Button open = MakeButton("Mở bản nháp (manifest.json)…", true);
            open.Click += (_, _) => OpenDraft(_host.ChooseManifest());
            page.Children.Add(open);
        }
        else
        {
            if (!_forms.TryGetValue(id, out Dictionary<string, string>? values))
                _forms[id] = values = action.Fields.Where(f => f.Default != "").ToDictionary(f => f.Name, f => f.Default);
            foreach (UiField field in action.Fields)
                page.Children.Add(FieldRow(field, values));
            ShowStartButtons(action);
        }
        page.Children.Add(_buttons);
        page.Children.Add(_result);
    }

    // ---- Running tools

    private void ShowStartButtons(UiAction action)
    {
        _buttons.Children.Clear();
        _apply = null;
        if (action.Kind == "preview")
        {
            AddButton("Xem trước", true).Click += (_, _) => Start(() => PreviewAsync(action));
            _apply = AddButton("Áp dụng đúng bản xem trước", false);
            _apply.IsEnabled = false;
            _apply.Click += (_, _) => AskThen("Bản vẽ sẽ được sửa và LƯU đúng như bản xem trước. Sau khi lưu, không thể hoàn tác từ bảng này.",
                                              action, () => ApplyAsync(action));
        }
        else if (action.Kind == "confirm")
        {
            AddButton("Thực hiện…", true).Click += (_, _) =>
            {
                if (FormArgs(action) is { } args)
                    AskThen(action.Confirm, action, () => RunAsync(action, args, "confirm"));
            };
        }
        else
        {
            AddButton("Chạy", true).Click += (_, _) =>
            {
                if (FormArgs(action) is { } args)
                    Start(() => RunAsync(action, args, "read"));
            };
        }
    }

    /// <summary>
    /// Run from a click. AutoCAD does not always provide a synchronization context; without one, the code after "await"
    /// would run on another thread and the exception would close AutoCAD. Nothing may escape from here.
    /// </summary>
    private void Start(Func<Task> run)
    {
        SynchronizationContext? before = SynchronizationContext.Current;
        try
        {
            SynchronizationContext.SetSynchronizationContext(new DispatcherSynchronizationContext(Dispatcher));
            _ = Guarded(run);  // never fails
        }
        finally
        {
            SynchronizationContext.SetSynchronizationContext(before);
        }
    }

    private async Task Guarded(Func<Task> run)
    {
        try
        {
            await run();
        }
        catch (Exception ex)
        {
            ShowMessage(ResultLevel.Bad, "Lỗi của bảng điều khiển. Hãy kiểm tra bản vẽ trước khi chạy lại.\n\n" + ex.Message);
        }
    }

    private JsonObject? FormArgs(UiAction action)
    {
        (JsonObject args, List<string> errors) = UiCatalog.BuildArgs(action, _forms[action.Id]);
        if (errors.Count == 0)
            return args;
        ShowMessage(ResultLevel.Warning, string.Join("\n", errors));
        return null;
    }

    private string Signature(JsonObject args) => _host.DrawingKey() + "\n" + args.ToJsonString();

    private async Task PreviewAsync(UiAction action)
    {
        InvalidatePreview();
        if (FormArgs(action) is not { } args)
            return;
        string signature = Signature(args);
        ToolReply? reply = await RunAsync(action, UiCatalog.Merge(args, action.Preview), "preview");
        // The tool must confirm that it only previewed.
        if (reply is not { Ok: true, Data: { } data } || data["dry_run"]?.ToString() != "true")
            return;
        if (Signature(args) != signature)
        {
            ShowMessage(ResultLevel.Warning, "Bản vẽ đã đổi trong lúc xem trước. Hãy xem trước lại.");
            return;
        }
        JsonObject apply = UiCatalog.Merge(args, action.Apply);
        foreach (string name in action.Pin)
        {
            if (data[name] is { } value)
                apply[name] = value.DeepClone();
        }
        _preview = (signature, apply);
        if (_apply is not null)
            _apply.IsEnabled = true;
    }

    private async Task ApplyAsync(UiAction action)
    {
        if (_preview is not { } preview || FormArgs(action) is not { } args)
            return;
        bool same = Signature(args) == preview.Signature;
        InvalidatePreview();  // one preview can be applied only once
        if (!same)
        {
            ShowMessage(ResultLevel.Warning, "Thông tin hoặc bản vẽ đã đổi. Hãy xem trước lại.");
            return;
        }
        await RunAsync(action, preview.Args, "apply");
    }

    private void InvalidatePreview()
    {
        _preview = null;
        if (_apply is not null)
            _apply.IsEnabled = false;
    }

    /// <summary>Show a question with its own buttons. Nothing runs before the second click.</summary>
    private void AskThen(string question, UiAction action, Func<Task> run)
    {
        List<UIElement> normal = [.. _buttons.Children.OfType<UIElement>()];
        _buttons.Children.Clear();
        _buttons.Children.Add(ResultView.Banner(ResultLevel.Warning, question, _theme));
        SetFormEnabled(false);
        void Restore()
        {
            _buttons.Children.Clear();
            foreach (UIElement element in normal)
                _buttons.Children.Add(element);
            SetFormEnabled(true);
        }
        AddButton("Xác nhận và thực hiện", true).Click += (_, _) =>
        {
            Restore();
            if (ReferenceEquals(_action, action))
                Start(run);
        };
        AddButton("Hủy", false).Click += (_, _) => Restore();
    }

    private async Task<ToolReply?> RunAsync(UiAction action, JsonObject args, string phase)
    {
        if (IsRunning)
            return null;
        if (_host.BusyReason() is { } busy)
        {
            ShowMessage(ResultLevel.Warning, busy);
            return null;
        }
        bool writes = phase is "apply" or "confirm" or "approve";
        IsRunning = true;
        SetFormEnabled(false);
        _scroll.IsEnabled = false;
        _result.Children.Clear();
        _result.Children.Add(ResultView.Banner(ResultLevel.Info, (action.Slow ? "Đang chạy, có thể mất vài phút. " : "Đang chạy. ")
            + "Chưa thao tác trong AutoCAD cho đến khi xong.", _theme));
        _result.Children.Add(new ProgressBar { IsIndeterminate = true, Height = 6, Margin = new Thickness(0, 0, 0, 8) });
        ToolReply reply;
        try
        {
            reply = await Task.Run(() => _server.CallAsync(action.Tool, args, writes));
        }
        catch (Exception ex)
        {
            reply = new ToolReply(false, null, ex.Message, writes);
        }
        finally
        {
            IsRunning = false;
            _scroll.IsEnabled = true;
            SetFormEnabled(true);
        }
        if (reply is { Ok: true, Data: { } data })
        {
            _result.Children.Clear();
            _result.Children.Add(ResultView.Build(data, phase, _theme));
            AddResultButtons(data);
        }
        else if (reply.Unknown)
        {
            ShowMessage(ResultLevel.Bad, "CHƯA RÕ TRẠNG THÁI. KHÔNG LƯU và không chạy lại. Hãy kiểm tra các bản vẽ và file trước.\n\n" + reply.Error);
        }
        else
        {
            string note = writes && !reply.Error.Contains("[rolled back]", StringComparison.Ordinal)
                ? "\n\nMột số bản vẽ hoặc file có thể đã thay đổi. Hãy kiểm tra trước khi chạy lại." : "";
            ShowMessage(ResultLevel.Bad, "KHÔNG HOÀN TẤT\n\n" + reply.Error + note);
        }
        return reply;
    }

    private void AddResultButtons(JsonObject data)
    {
        string? folder = (data["issued"] ?? data["draft"])?.ToString();
        if (folder is null)
            return;
        Button open = MakeButton("Mở thư mục", false);
        open.Click += (_, _) => _host.OpenFolder(folder);
        _result.Children.Insert(1, open);
        if (data["issued"] is null && _catalog.Actions.FirstOrDefault(a => a.Kind == "approve") is { } approve)
        {
            Button next = MakeButton("Xem và duyệt bản nháp này", true);
            next.Click += (_, _) =>
            {
                ShowAction(approve.Id);
                OpenDraft(Path.Combine(folder, "manifest.json"));
            };
            _result.Children.Insert(2, next);
        }
    }

    // ---- Release approval

    private void OpenDraft(string? manifest)
    {
        if (manifest is null || _action is not { Kind: "approve" } action)
            return;
        _buttons.Children.Clear();
        _result.Children.Clear();
        try
        {
            _draft = ReleaseDraft.Load(manifest);
        }
        catch (Exception ex)
        {
            _draft = null;
            ShowMessage(ResultLevel.Bad, "Không mở được bản nháp: " + ex.Message);
            return;
        }
        ReleaseDraft draft = _draft;
        _buttons.Children.Add(new TextBlock { Text = draft.Name, FontWeight = FontWeights.Bold, FontSize = 15, Foreground = _theme.Text });
        _buttons.Children.Add(Note("Mã bản nháp: " + draft.ReleaseId));
        AddButton("Mở thư mục để xem mọi file", false).Click += (_, _) => _host.OpenFolder(draft.Folder);
        _buttons.Children.Add(Note("Ghi rõ từng mục: ai xác nhận và bằng cách nào, hoặc vì sao không áp dụng. Không mục nào được điền sẵn hay lưu lại."));
        var answers = new Dictionary<string, string>();
        foreach ((string key, string text) in draft.Confirmations)
            _buttons.Children.Add(LabelledBox(ConfirmationText(key, text), key, value => answers[key] = value));
        string approvedBy = "";
        _buttons.Children.Add(LabelledBox("Người duyệt (đúng như APPROVED_BY trong khung tên) *", "approved_by", value => approvedBy = value));
        var reviewed = new CheckBox
        {
            Content = new TextBlock { Text = "Tôi đã xem mọi trang PDF và mọi file của bản nháp này.", TextWrapping = TextWrapping.Wrap, Foreground = _theme.Text },
            Margin = new Thickness(0, 4, 0, 8),
        };
        AutomationProperties.SetName(reviewed, "Đã xem bản nháp");
        _buttons.Children.Add(reviewed);
        AddButton("Phát hành…", true).Click += (_, _) =>
        {
            (JsonObject args, List<string> errors) = draft.Approve(approvedBy, answers, reviewed.IsChecked == true);
            if (errors.Count > 0)
                ShowMessage(ResultLevel.Warning, string.Join("\n", errors));
            else
                AskThen($"{draft.Name}: {action.Confirm}", action, () => RunAsync(action, UiCatalog.Merge(action.Args, args), "approve"));
        };
    }

    private static readonly Dictionary<string, string> ManualTexts = new()
    {
        ["drawings"] = "Đã xem mọi trang PDF: chữ, font, phần chồng nhau và vị trí",
        ["tables"] = "Mọi bảng trên bản vẽ khớp với báo cáo (bảng không tự cập nhật)",
        ["calculations"] = "Tải, tiết diện dây, sụt áp, cài đặt bảo vệ và khả năng chịu ngắn mạch",
        ["thermal"] = "Nhiệt trong tủ và cách tản nhiệt",
        ["panel"] = "Khoảng hở, chiều sâu, máng dây, thanh DIN, cầu đấu, thanh cái và nối PE",
        ["safety"] = "Chức năng an toàn và mức PL/SIL, do người có chuyên môn kiểm tra",
        ["emc"] = "EMC: biến tần, cáp chống nhiễu và cách nối màn chắn",
        ["cable_lengths"] = "Chiều dài cáp (không có trong BOM)",
    };

    /// <summary>Vietnamese text for the fixed checks. Unknown keys keep the text of the tool, so nothing is hidden.</summary>
    public static string ConfirmationText(string key, string text)
    {
        (string kind, string rest) = key.Split(':', 2) is [var a, var b] ? (a, b) : (key, "");
        return kind switch
        {
            "manual" when ManualTexts.TryGetValue(rest, out string? known) => known,
            "source" => $"{rest}: chưa lưu nguồn của hãng trong part_sources.csv",
            "pin" => $"{rest}: có đầu dây chưa có số chân",
            "review" => $"Kỹ sư xem: {text}",
            _ => text.Length > 0 ? text : key,
        } + " *";
    }

    // ---- Form

    private StackPanel LabelledBox(string label, string name, Action<string> changed)
    {
        var row = new StackPanel { Margin = new Thickness(0, 0, 0, 8) };
        row.Children.Add(new TextBlock { Text = label, Foreground = _theme.Text, TextWrapping = TextWrapping.Wrap, Margin = new Thickness(0, 0, 0, 2) });
        TextBox box = MakeBox("");
        AutomationProperties.SetName(box, name);
        box.TextChanged += (_, _) => changed(box.Text);
        row.Children.Add(box);
        return row;
    }

    private StackPanel FieldRow(UiField field, Dictionary<string, string> values)
    {
        var row = new StackPanel { Margin = new Thickness(0, 6, 0, 2) };
        string value = values.GetValueOrDefault(field.Name, "");
        void Changed(string text)
        {
            values[field.Name] = text;
            InvalidatePreview();
        }
        if (field.Type == "check")
        {
            var check = new CheckBox { Content = new TextBlock { Text = field.Label, TextWrapping = TextWrapping.Wrap }, IsChecked = value == "true", Foreground = _theme.Text };
            AutomationProperties.SetName(check, field.Name);
            check.Click += (_, _) => Changed(check.IsChecked == true ? "true" : "");
            row.Children.Add(check);
            return row;
        }
        row.Children.Add(new TextBlock { Text = field.Label + (field.Required ? " *" : ""), Foreground = _theme.Text, TextWrapping = TextWrapping.Wrap, Margin = new Thickness(0, 0, 0, 2) });
        if (field.Type == "choice")
        {
            // Standard combo box colours: its drop-down does not follow the panel's colours.
            var combo = new ComboBox { Padding = new Thickness(6, 4, 6, 4) };
            AutomationProperties.SetName(combo, field.Name);
            if (!field.Required)
                combo.Items.Add(new ComboBoxItem { Content = "(không chọn)", Tag = "" });
            foreach (List<string> option in field.Options)
                combo.Items.Add(new ComboBoxItem { Content = option[1], Tag = option[0] });
            combo.SelectedItem = combo.Items.OfType<ComboBoxItem>().FirstOrDefault(i => (string)i.Tag == value);
            combo.SelectionChanged += (_, _) => Changed((combo.SelectedItem as ComboBoxItem)?.Tag as string ?? "");
            row.Children.Add(combo);
        }
        else
        {
            TextBox box = MakeBox(value);
            AutomationProperties.SetName(box, field.Name);
            box.TextChanged += (_, _) => Changed(box.Text);
            row.Children.Add(box);
            if (field.Type == "handle")
            {
                Button pick = MakeButton("Lấy từ bản vẽ", false);
                pick.Margin = new Thickness(0, 4, 0, 0);
                pick.Click += (_, _) =>
                {
                    if (_host.SelectedHandle() is { } handle)
                    {
                        box.Text = handle;
                        _result.Children.Clear();  // an older message or preview was about another object
                    }
                    else
                        ShowMessage(ResultLevel.Warning, "Hãy chọn đúng một ký hiệu trên bản vẽ, rồi bấm lại.");
                };
                row.Children.Add(pick);
            }
        }
        if (field.Hint.Length > 0)
            row.Children.Add(new TextBlock { Text = field.Hint, Foreground = _theme.Muted, FontSize = 11, TextWrapping = TextWrapping.Wrap });
        return row;
    }

    // ---- Elements

    private StackPanel NewPage()
    {
        Background = _theme.Back;
        var page = new StackPanel { Margin = new Thickness(12) };
        page.Children.Add(new TextBlock { Text = "Bản vẽ: " + _host.DrawingName(), Foreground = _theme.Muted, FontSize = 11, TextTrimming = TextTrimming.CharacterEllipsis, Margin = new Thickness(0, 0, 0, 8) });
        _scroll.Content = page;
        _scroll.ScrollToTop();
        return page;
    }

    private void SetFormEnabled(bool enabled)
    {
        if (_scroll.Content is not StackPanel page)
            return;
        foreach (UIElement element in page.Children)
        {
            if (element != _buttons && element != _result)
                element.IsEnabled = enabled;
        }
    }

    private void ShowMessage(ResultLevel level, string text)
    {
        _result.Children.Clear();
        _result.Children.Add(ResultView.Banner(level, text, _theme));
        _result.BringIntoView();
    }

    private TextBlock Note(string text) => new()
    {
        Text = text, Foreground = _theme.Muted, TextWrapping = TextWrapping.Wrap, Margin = new Thickness(0, 2, 0, 8),
    };

    private TextBox MakeBox(string text) => new()
    {
        Text = text, Padding = new Thickness(6, 4, 6, 4), Background = _theme.Input, Foreground = _theme.Text, CaretBrush = _theme.Text, BorderBrush = _theme.Border,
    };

    private Button AddButton(string text, bool primary)
    {
        Button button = MakeButton(text, primary);
        button.Margin = new Thickness(0, 0, 0, 6);
        button.HorizontalAlignment = HorizontalAlignment.Stretch;
        _buttons.Children.Add(button);
        return button;
    }

    private Button MakeButton(string text, bool primary)
    {
        var button = new Button
        {
            Content = new TextBlock { Text = text, TextWrapping = TextWrapping.Wrap, TextAlignment = TextAlignment.Center },
            Padding = new Thickness(12, 6, 12, 6),
            Template = FlatTemplate(),
            Background = primary ? _theme.Accent : _theme.Card,
            Foreground = primary ? Brushes.White : _theme.Text,
            BorderBrush = primary ? _theme.Accent : _theme.Border,
            BorderThickness = new Thickness(1),
        };
        AutomationProperties.SetName(button, text);
        return button;
    }

    /// <summary>Flat button that still shows hover, keyboard focus and the disabled state.</summary>
    private ControlTemplate FlatTemplate()
    {
        var border = new FrameworkElementFactory(typeof(Border), "border");
        border.SetValue(Border.CornerRadiusProperty, new CornerRadius(4));
        foreach ((DependencyProperty target, DependencyProperty source) in new[]
                 { (Border.BackgroundProperty, BackgroundProperty), (Border.BorderBrushProperty, BorderBrushProperty),
                   (Border.BorderThicknessProperty, BorderThicknessProperty), (Border.PaddingProperty, PaddingProperty) })
            border.SetValue(target, new TemplateBindingExtension(source));
        var content = new FrameworkElementFactory(typeof(ContentPresenter));
        content.SetValue(HorizontalAlignmentProperty, new TemplateBindingExtension(HorizontalContentAlignmentProperty));
        border.AppendChild(content);
        var template = new ControlTemplate(typeof(Button)) { VisualTree = border };
        Trigger On(DependencyProperty property, bool value, double opacity)
        {
            var trigger = new Trigger { Property = property, Value = value };
            trigger.Setters.Add(new Setter(OpacityProperty, opacity, "border"));
            return trigger;
        }
        template.Triggers.Add(On(IsMouseOverProperty, true, 0.85));
        var focus = new Trigger { Property = IsKeyboardFocusedProperty, Value = true };
        focus.Setters.Add(new Setter(Border.BorderBrushProperty, Brushes.Orange, "border"));
        template.Triggers.Add(focus);
        template.Triggers.Add(On(IsEnabledProperty, false, 0.45));
        return template;
    }
}
