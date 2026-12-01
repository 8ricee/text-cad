using System.Diagnostics;
using System.IO;
using System.Windows.Input;
using Autodesk.AutoCAD.ApplicationServices;
using Autodesk.AutoCAD.EditorInput;
using Autodesk.AutoCAD.Runtime;
using Autodesk.AutoCAD.Windows;
using Autodesk.Windows;
using AcadApp = Autodesk.AutoCAD.ApplicationServices.Application;

[assembly: CommandClass(typeof(Agy.AutoCadBridge.Ui.PanelHost))]

namespace Agy.AutoCadBridge.Ui;

/// <summary>The AutoCAD side of the panel: the AGYPANEL command, the palette and the ribbon tab.</summary>
public sealed class PanelHost : IPanelHost
{
    public const string CommandName = "AGYPANEL";
    private const string TabId = "AGY_ACADE_TAB";
    private static readonly Guid PaletteId = new("5E0C2B57-8C0B-4B0E-9D6D-3F1D6B0A7C41");
    private static readonly TimeSpan ToolTimeout = TimeSpan.FromMinutes(35);  // the Gatekeeper itself stops after 30 minutes
    private static UiCatalog? _catalog;
    private static PaletteSet? _palette;
    private static ToolPanel? _panel;

    /// <summary>Called once at startup. A problem with the panel must never stop the bridge.</summary>
    public static void Initialize()
    {
        try
        {
            _catalog = UiCatalog.Load();
            AcadApp.SystemVariableChanged += OnSystemVariableChanged;
            if (ComponentManager.Ribbon is null)
                ComponentManager.ItemInitialized += OnRibbonReady;
            else
                AddRibbonTab();
        }
        catch (System.Exception ex)
        {
            Debug.WriteLine($"Agy panel: {ex}");
        }
    }

    private static void OnRibbonReady(object? sender, RibbonItemEventArgs e)
    {
        if (ComponentManager.Ribbon is null)
            return;
        ComponentManager.ItemInitialized -= OnRibbonReady;
        Try(AddRibbonTab);
    }

    private static void OnSystemVariableChanged(object sender, Autodesk.AutoCAD.ApplicationServices.SystemVariableChangedEventArgs e)
    {
        if (e.Name.Equals("WSCURRENT", StringComparison.OrdinalIgnoreCase))
            Try(AddRibbonTab);  // another workspace builds the ribbon again
        else if (e.Name.Equals("COLORTHEME", StringComparison.OrdinalIgnoreCase))
            Try(() => _panel?.SetTheme(CurrentTheme()));
    }

    private static void Try(Action action)
    {
        try { action(); }
        catch (System.Exception ex) { Debug.WriteLine($"Agy panel: {ex}"); }
    }

    private static PanelTheme CurrentTheme() =>
        Convert.ToInt32(AcadApp.GetSystemVariable("COLORTHEME")) == 1 ? PanelTheme.Light : PanelTheme.Dark;

    private static void AddRibbonTab()
    {
        RibbonControl? ribbon = ComponentManager.Ribbon;
        if (ribbon is null || _catalog is null || ribbon.FindTab(TabId) is not null)
            return;
        var source = new RibbonPanelSource { Title = "Công cụ ACADE" };
        foreach (UiGroup group in _catalog.Groups)
        {
            source.Items.Add(new RibbonButton
            {
                Text = group.Title,
                ShowText = true,
                ShowImage = false,
                Size = RibbonItemSize.Large,
                Orientation = System.Windows.Controls.Orientation.Vertical,
                ToolTip = group.Hint,
                CommandParameter = group.Id,
                CommandHandler = new OpenGroup(),
            });
            source.Items.Add(new RibbonSeparator());
        }
        var tab = new RibbonTab { Title = "Agy ACADE", Id = TabId };
        tab.Panels.Add(new RibbonPanel { Source = source });
        ribbon.Tabs.Add(tab);
    }

    private sealed class OpenGroup : ICommand
    {
        public event EventHandler? CanExecuteChanged { add { } remove { } }

        public bool CanExecute(object? parameter) => true;

        // Only shows the panel: it sends nothing to the command line, so it cannot cancel a running command.
        // AutoCAD normally passes the button itself; its command parameter is accepted too.
        public void Execute(object? parameter) =>
            Try(() => Show(parameter as string ?? (parameter as RibbonCommandItem)?.CommandParameter as string));
    }

    [CommandMethod(CommandName, CommandFlags.Session | CommandFlags.NoHistory)]
    public static void ShowCommand()
    {
        try
        {
            Show(null);
        }
        catch (System.Exception ex)
        {
            AcadApp.DocumentManager.MdiActiveDocument?.Editor.WriteMessage($"\nKhông mở được bảng Agy ACADE: {ex.Message}\n");
        }
    }

    private static void Show(string? group)
    {
        if (_palette is null)
        {
            _catalog ??= UiCatalog.Load();
            _panel = new ToolPanel(_catalog, new ToolServer(ToolServer.DefaultConfig, ToolTimeout), new PanelHost(), CurrentTheme());
            var palette = new PaletteSet("Agy ACADE", CommandName, PaletteId)
            {
                Style = PaletteSetStyles.ShowCloseButton | PaletteSetStyles.ShowAutoHideButton | PaletteSetStyles.ShowPropertiesMenu,
                DockEnabled = DockSides.Left | DockSides.Right,
                // AutoCAD opened the palette at its minimum size, not at Size, so the minimum must be large enough to work with.
                MinimumSize = new System.Drawing.Size(360, 600),
                KeepFocus = true,
            };
            palette.AddVisual("Công cụ", _panel);
            palette.Size = new System.Drawing.Size(400, 720);
            _palette = palette;
        }
        _palette.Visible = true;
        if (group is not null)
            _panel!.ShowGroup(group);
    }

    // ---- IPanelHost

    public string? BusyReason()
    {
        Document? doc = AcadApp.DocumentManager.MdiActiveDocument;
        if (doc is null)
            return "Hãy mở một bản vẽ (có thể là bản vẽ trống).";
        return doc.Editor.IsQuiescent && Convert.ToInt32(AcadApp.GetSystemVariable("CMDACTIVE")) == 0
            ? null : "AutoCAD đang chạy một lệnh. Hãy kết thúc lệnh đó rồi thử lại.";
    }

    public string DrawingKey() => AcadApp.DocumentManager.MdiActiveDocument is { } doc ? $"{doc.Name}|{doc.UnmanagedObject}" : "";

    public string DrawingName() => AcadApp.DocumentManager.MdiActiveDocument is { } doc ? Path.GetFileName(doc.Name) : "(chưa mở)";

    public string? SelectedHandle()
    {
        Document? doc = AcadApp.DocumentManager.MdiActiveDocument;
        if (doc is null || BusyReason() is not null)
            return null;
        PromptSelectionResult selection = doc.Editor.SelectImplied();
        return selection.Status == PromptStatus.OK && selection.Value.Count == 1
            ? selection.Value.GetObjectIds()[0].Handle.ToString() : null;
    }

    public string? ChooseManifest()
    {
        var dialog = new Microsoft.Win32.OpenFileDialog { Title = "Chọn manifest.json của bản nháp", Filter = "manifest.json|manifest.json", CheckFileExists = true };
        return dialog.ShowDialog() == true ? dialog.FileName : null;
    }

    public void OpenFolder(string path)
    {
        string full = Path.GetFullPath(path);
        if (Directory.Exists(full))
            Process.Start(new ProcessStartInfo(full) { UseShellExecute = true, Verb = "open" })?.Dispose();
    }
}
