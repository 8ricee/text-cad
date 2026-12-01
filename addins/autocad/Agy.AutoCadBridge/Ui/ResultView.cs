using System.Data;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;

namespace Agy.AutoCadBridge.Ui;

public enum ResultLevel { Info, Good, Warning, Bad }

/// <summary>Shows a tool result: a clear verdict, then problems, warnings and all other data.</summary>
public static class ResultView
{
    private static readonly JsonSerializerOptions Pretty = new() { WriteIndented = true, Encoder = System.Text.Encodings.Web.JavaScriptEncoder.UnsafeRelaxedJsonEscaping };
    private static readonly string[] VerdictKeys = ["allowed", "ready", "passed", "matches", "up_to_date", "ok"];
    private static readonly string[] ProblemKeys =
        ["blockers", "errors", "error", "issues", "differences", "standard_errors", "stale", "failed_step", "suggestion_error", "pending_parents",
         "problems", "missing_data", "outdated"];

    public static readonly Dictionary<string, string> Labels = new()
    {
        ["blockers"] = "Lỗi chặn phát hành", ["errors"] = "Lỗi", ["error"] = "Lỗi", ["issues"] = "Vấn đề", ["differences"] = "Khác chuẩn",
        ["standard_errors"] = "Khác chuẩn", ["stale"] = "Dữ liệu đã cũ", ["warnings"] = "Cảnh báo", ["engineer_review"] = "Kỹ sư phải xem",
        ["problems"] = "Dữ liệu sai", ["missing_data"] = "Thiếu dữ liệu", ["outdated"] = "Số dây chưa cập nhật", ["manual_steps"] = "Các bước làm tay",
        ["wire_types"] = "Loại dây", ["strips"] = "Dải cầu đấu", ["cables"] = "Cáp", ["cores"] = "Lõi cáp", ["dry_run"] = "Chỉ xem trước",
        ["pending_parents"] = "Tiếp điểm chưa có cuộn dây", ["suggestion_error"] = "Không gợi ý được vị trí", ["failed_step"] = "Bước bị lỗi",
        ["counts"] = "Số lượng", ["samples"] = "Ví dụ lỗi", ["changes"] = "Thay đổi", ["compare_by_eye"] = "Trang phải xem bằng mắt",
        ["confirmations_needed"] = "Cần người xác nhận", ["not_checked"] = "Chưa kiểm tra", ["rows"] = "Dữ liệu", ["total"] = "Tổng số",
        ["active_wdp"] = "Dự án", ["active_drawing"] = "Bản vẽ", ["drawing_in_project"] = "Bản vẽ thuộc dự án", ["project"] = "Dự án",
        ["draft"] = "Thư mục bản nháp", ["issued"] = "Thư mục phát hành", ["release_id"] = "Mã bản nháp", ["revision"] = "Phiên bản",
        ["before"] = "Trước", ["after"] = "Sau", ["to_place"] = "Sẽ đặt", ["tables"] = "Các bảng", ["symbols"] = "Ký hiệu", ["wires"] = "Dây",
        ["arrows"] = "Mũi tên", ["dots"] = "Điểm nối", ["wire_numbers"] = "Số dây", ["files"] = "File", ["origin_x"] = "Vị trí X",
    };

    private static bool IsEmpty(JsonNode? node) => node switch
    {
        null => true,
        JsonArray a => a.Count == 0,
        JsonObject o => o.Count == 0,
        JsonValue v => v.ToString().Length == 0,
        _ => false,
    };

    /// <summary>The verdict. Good only if the tool itself says so and reports no problem; a finished call alone is not a pass.</summary>
    public static (ResultLevel Level, string Text) Verdict(JsonObject data, string phase)
    {
        bool problems = ProblemKeys.Any(k => !IsEmpty(data[k])) || data["drawing_in_project"]?.ToString() == "false";
        bool review = !IsEmpty(data["warnings"]) || !IsEmpty(data["engineer_review"]) || !IsEmpty(data["confirmations_needed"]) || !IsEmpty(data["compare_by_eye"]);
        List<bool> verdicts = [.. VerdictKeys.Select(k => data[k]).OfType<JsonValue>().Where(v => v.GetValueKind() is JsonValueKind.True or JsonValueKind.False)
            .Select(v => v.GetValue<bool>())];
        if (verdicts.Contains(false))
            return (ResultLevel.Bad, phase == "approve" ? "CHƯA PHÁT HÀNH: xem các mục bên dưới" : "CHƯA ĐẠT: xem các mục bên dưới");
        if (phase == "preview")
            return problems ? (ResultLevel.Warning, "BẢN XEM TRƯỚC, có vấn đề. Chưa thay đổi gì.")
                : review ? (ResultLevel.Warning, "BẢN XEM TRƯỚC, có mục phải xem. Chưa thay đổi gì.") : (ResultLevel.Info, "BẢN XEM TRƯỚC. Chưa thay đổi gì.");
        if (problems)
            return (ResultLevel.Warning, "Có vấn đề cần xử lý: xem bên dưới");
        if (phase is "apply" or "confirm" or "approve")
            return review ? (ResultLevel.Warning, "Đã thực hiện. Còn mục phải xem bên dưới.") : (ResultLevel.Info, "Đã thực hiện.");
        if (verdicts.Count > 0)
            return review ? (ResultLevel.Warning, "Kiểm tra đạt, còn mục phải xem bên dưới.") : (ResultLevel.Good, "Kiểm tra đạt.");
        return review ? (ResultLevel.Warning, "Đã có kết quả. Còn mục phải xem bên dưới.") : (ResultLevel.Info, "Đã có kết quả.");
    }

    public static UIElement Build(JsonObject data, string phase, PanelTheme theme)
    {
        var root = new StackPanel();
        (ResultLevel level, string text) = Verdict(data, phase);
        root.Children.Add(Banner(level, text, theme));
        string[] first = [.. ProblemKeys, "warnings", "engineer_review", "confirmations_needed", "not_checked", "compare_by_eye"];
        foreach (string key in first.Where(k => !IsEmpty(data[k])))
            root.Children.Add(Section(key, data[key]!, theme, expanded: true));
        // Simple values together, then lists and groups.
        var simple = new JsonObject();
        foreach ((string key, JsonNode? value) in data)
        {
            if (!first.Contains(key) && value is JsonValue)
                simple[key] = value.DeepClone();
        }
        if (simple.Count > 0)
            root.Children.Add(Section("Thông tin", simple, theme, expanded: true));
        foreach ((string key, JsonNode? value) in data)
        {
            if (!first.Contains(key) && value is JsonArray or JsonObject && !first.Contains(key) && !IsEmpty(value))
                root.Children.Add(Section(key, value!, theme, expanded: key is "rows" or "before" or "after" or "to_place" or "tables" or "counts"));
        }
        return root;
    }

    public static Border Banner(ResultLevel level, string text, PanelTheme theme) => new()
    {
        Background = theme.Level(level),
        CornerRadius = new CornerRadius(4),
        Padding = new Thickness(10, 8, 10, 8),
        Margin = new Thickness(0, 4, 0, 8),
        Child = new TextBlock { Text = text, Foreground = Brushes.White, FontWeight = FontWeights.SemiBold, TextWrapping = TextWrapping.Wrap },
    };

    private static Expander Section(string key, JsonNode value, PanelTheme theme, bool expanded)
    {
        int count = value switch { JsonArray a => a.Count, _ => 0 };
        return new Expander
        {
            // A text block: in a plain string, WPF would hide "_" and use the next letter as a shortcut key.
            Header = new TextBlock { Text = Labels.GetValueOrDefault(key, key) + (count > 0 ? $" ({count})" : "") },
            Foreground = theme.Text,
            IsExpanded = expanded,
            Margin = new Thickness(0, 0, 0, 6),
            Content = Content(value, theme),
        };
    }

    private static UIElement Content(JsonNode value, PanelTheme theme)
    {
        if (value is JsonArray array && array.Count > 0 && array.All(i => i is JsonObject o && o.All(p => p.Value is null or JsonValue)))
            return Table(array, theme);
        string text = value switch
        {
            JsonArray a when a.All(i => i is null or JsonValue) => string.Join("\n", a.Select(i => "• " + i)),
            JsonObject o when o.All(p => p.Value is null or JsonValue) => string.Join("\n", o.Select(p => $"{Labels.GetValueOrDefault(p.Key, p.Key)}: {Value(p.Value)}")),
            JsonValue v => Value(v),
            _ => value.ToJsonString(Pretty),
        };
        // A read-only text box, so the text can be selected and copied.
        return new TextBox
        {
            Text = text,
            IsReadOnly = true,
            TextWrapping = TextWrapping.Wrap,
            BorderThickness = new Thickness(0),
            Background = Brushes.Transparent,
            Foreground = theme.Text,
            Margin = new Thickness(8, 4, 0, 4),
        };
    }

    private static string Value(JsonNode? value) => value?.GetValueKind() switch
    {
        null or JsonValueKind.Null => "(trống)",
        JsonValueKind.True => "Có",
        JsonValueKind.False => "Không",
        _ when value.ToString().Length == 0 => "(trống)",
        _ => value.ToString(),
    };

    public static DataTable ToTable(JsonArray rows)
    {
        var table = new DataTable();
        foreach (string name in rows.OfType<JsonObject>().SelectMany(o => o.Select(p => p.Key)).Distinct())
            table.Columns.Add(name);
        foreach (JsonObject row in rows.OfType<JsonObject>())
        {
            DataRow target = table.NewRow();
            foreach ((string key, JsonNode? cell) in row)
                target[key] = cell?.ToString() ?? "";
            table.Rows.Add(target);
        }
        return table;
    }

    private static DataGrid Table(JsonArray rows, PanelTheme theme)
    {
        DataTable table = ToTable(rows);
        var grid = new DataGrid
        {
            AutoGenerateColumns = false,
            IsReadOnly = true,
            ItemsSource = table.DefaultView,
            MaxHeight = 320,
            HeadersVisibility = DataGridHeadersVisibility.Column,
            GridLinesVisibility = DataGridGridLinesVisibility.Horizontal,
            HorizontalGridLinesBrush = theme.Border,
            Background = theme.Card,
            RowBackground = theme.Card,
            Foreground = theme.Text,
            BorderBrush = theme.Border,
            Margin = new Thickness(0, 4, 0, 4),
        };
        var header = new Style(typeof(System.Windows.Controls.Primitives.DataGridColumnHeader));
        header.Setters.Add(new Setter(Control.BackgroundProperty, theme.Input));
        header.Setters.Add(new Setter(Control.ForegroundProperty, theme.Text));
        header.Setters.Add(new Setter(Control.PaddingProperty, new Thickness(6, 3, 6, 3)));
        grid.ColumnHeaderStyle = header;
        foreach (DataColumn column in table.Columns)
        {
            // Escaped, because names such as "a.b" or "x[0]" would be read as a path.
            string path = "[" + column.ColumnName.Replace("^", "^^").Replace("]", "^]").Replace(",", "^,") + "]";
            grid.Columns.Add(new DataGridTextColumn
            {
                Header = new TextBlock { Text = Labels.GetValueOrDefault(column.ColumnName, column.ColumnName) },
                Binding = new System.Windows.Data.Binding(path),
                MaxWidth = 260,
            });
        }
        return grid;
    }
}

/// <summary>Colours for AutoCAD's dark and light interface.</summary>
public sealed record PanelTheme(Brush Back, Brush Card, Brush Input, Brush Text, Brush Muted, Brush Border, Brush Accent)
{
    private static SolidColorBrush B(byte r, byte g, byte b)
    {
        var brush = new SolidColorBrush(Color.FromRgb(r, g, b));
        brush.Freeze();
        return brush;
    }

    private static readonly Brush GoodBrush = B(0x1E, 0x7B, 0x4B), WarningBrush = B(0x9A, 0x62, 0x00), BadBrush = B(0xB3, 0x2D, 0x2D), InfoBrush = B(0x2B, 0x62, 0x9E);

    public static readonly PanelTheme Dark = new(B(0x2B, 0x33, 0x3D), B(0x38, 0x42, 0x4E), B(0x1F, 0x26, 0x2E), B(0xF0, 0xF3, 0xF6), B(0xB4, 0xBF, 0xCB), B(0x5A, 0x68, 0x78), B(0x2B, 0x7C, 0xC4));
    public static readonly PanelTheme Light = new(B(0xF3, 0xF5, 0xF7), B(0xFF, 0xFF, 0xFF), B(0xFF, 0xFF, 0xFF), B(0x1B, 0x24, 0x2E), B(0x56, 0x63, 0x71), B(0xB8, 0xC2, 0xCC), B(0x1F, 0x6F, 0xB5));

    public Brush Level(ResultLevel level) => level switch
    {
        ResultLevel.Good => GoodBrush,
        ResultLevel.Warning => WarningBrush,
        ResultLevel.Bad => BadBrush,
        _ => InfoBrush,
    };
}
