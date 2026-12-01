using System.Globalization;
using System.IO;
using System.Security.Cryptography;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.Json.Serialization;

namespace Agy.AutoCadBridge.Ui;

public sealed record UiGroup(string Id, string Title, string Hint);

public sealed record UiField(string Name, string Label, string Type)
{
    public bool Required { get; init; }
    public bool Number { get; init; }  // the value of a choice is sent as a number
    public string Default { get; init; } = "";
    public string Hint { get; init; } = "";
    public List<List<string>> Options { get; init; } = [];
}

/// <summary>
/// One entry of the panel. Kind: read (changes nothing), preview (must be previewed before it is applied),
/// confirm (has no preview, asks first), approve (release approval, filled in by a person).
/// </summary>
public sealed record UiAction(string Id, string Group, string Kind, string Tool, string Title, string Help)
{
    public JsonObject Args { get; init; } = [];
    public JsonObject Preview { get; init; } = [];
    public JsonObject Apply { get; init; } = [];
    public List<string> Pin { get; init; } = [];  // values of the preview that must be used again when it is applied
    public List<UiField> Fields { get; init; } = [];
    public string Confirm { get; init; } = "";
    public bool Slow { get; init; }

    [JsonIgnore]
    public bool Writes => Kind != "read";
}

/// <summary>The panel's actions. They are embedded in the add-in, so the panel can only call the tools listed there.</summary>
public sealed class UiCatalog
{
    private static readonly JsonSerializerOptions Options = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
        UnmappedMemberHandling = JsonUnmappedMemberHandling.Disallow,
    };

    [JsonRequired] public int SchemaVersion { get; init; }
    public List<UiGroup> Groups { get; init; } = [];
    public List<UiAction> Actions { get; init; } = [];

    public static UiCatalog Load()
    {
        using Stream stream = typeof(UiCatalog).Assembly.GetManifestResourceStream("actions.json")
            ?? throw new InvalidOperationException("actions.json is not embedded");
        UiCatalog catalog = JsonSerializer.Deserialize<UiCatalog>(stream, Options) ?? throw new InvalidDataException("actions.json is empty");
        if (catalog.SchemaVersion != 1)
            throw new InvalidDataException($"actions.json: unknown version {catalog.SchemaVersion}");
        return catalog;
    }

    /// <summary>Tool arguments from the form, or the reasons why the form is not complete (in Vietnamese).</summary>
    public static (JsonObject Args, List<string> Errors) BuildArgs(UiAction action, IReadOnlyDictionary<string, string> values)
    {
        var args = (JsonObject)action.Args.DeepClone();
        var errors = new List<string>();
        foreach (UiField field in action.Fields)
        {
            string text = (values.GetValueOrDefault(field.Name) ?? "").Trim();
            if (text.Length == 0)
            {
                if (field.Required)
                    errors.Add($"Chưa nhập: {field.Label}");
                continue;
            }
            try
            {
                Set(args, field.Name, Parse(field, text));
            }
            catch (FormatException ex)
            {
                errors.Add($"{field.Label}: {ex.Message}");
            }
        }
        if (errors.Count == 0 && action.Id == "edit_component" && args["attributes"] is null)
            errors.Add("Chưa nhập thay đổi nào.");
        return (args, errors);
    }

    public static JsonObject Merge(JsonObject args, JsonObject more)
    {
        var result = (JsonObject)args.DeepClone();
        foreach ((string key, JsonNode? value) in more)
            result[key] = value?.DeepClone();
        return result;
    }

    private static JsonNode? Parse(UiField field, string text) => field.Type switch
    {
        "number" => ParseNumber(text),
        "integer" => int.TryParse(text, NumberStyles.AllowLeadingSign, CultureInfo.InvariantCulture, out int n)
            ? n : throw new FormatException("phải là số nguyên"),
        "choice" when field.Number => ParseNumber(text),
        "check" => text == "true",
        "list" => ParseList(text),
        "point" => ParsePoint(text),
        _ => text,
    };

    private static JsonArray ParseList(string text)
    {
        string[] items = text.Split([',', ';', '\n'], StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);
        if (items.Length == 0)
            throw new FormatException("chưa có giá trị nào");
        return new JsonArray([.. items.Select(i => (JsonNode?)JsonValue.Create(i))]);
    }

    private static JsonArray ParsePoint(string text)
    {
        string[] items = text.Split(';', StringSplitOptions.TrimEntries);
        return items.Length == 2 ? new JsonArray(ParseNumber(items[0]), ParseNumber(items[1]))
            : throw new FormatException("nhập dạng X; Y, ví dụ 25; 150");
    }

    /// <summary>"2,5" and "2.5" are the same. "1.000" is refused: it could mean 1 or 1000.</summary>
    public static double ParseNumber(string text)
    {
        string normal = text.Replace(',', '.');
        int separator = normal.IndexOf('.');
        if (separator >= 0 && normal.Length - separator - 1 == 3)
            throw new FormatException($"\"{text}\" có thể hiểu theo hai cách; không dùng dấu phân cách hàng nghìn");
        return double.TryParse(normal, NumberStyles.AllowDecimalPoint | NumberStyles.AllowLeadingSign, CultureInfo.InvariantCulture, out double value)
            && double.IsFinite(value) ? value : throw new FormatException("phải là một số");
    }

    /// <summary>"a.b" sets b in the object a.</summary>
    private static void Set(JsonObject args, string name, JsonNode? value)
    {
        string[] parts = name.Split('.', 2);
        if (parts.Length == 1)
        {
            args[name] = value;
            return;
        }
        if (args[parts[0]] is not JsonObject inner)
            args[parts[0]] = inner = [];
        inner[parts[1]] = value;
    }
}

/// <summary>A release draft. Its id is the SHA-256 of manifest.json, exactly as in acade_release.py.</summary>
public sealed record ReleaseDraft(string Folder, string ReleaseId, string Name, IReadOnlyDictionary<string, string> Confirmations)
{
    public const int MinAnswer = 5;

    public static ReleaseDraft Load(string manifestPath)
    {
        byte[] raw = File.ReadAllBytes(manifestPath);
        string folder = Path.GetDirectoryName(Path.GetFullPath(manifestPath))!;
        string id = Convert.ToHexStringLower(SHA256.HashData(raw));
        JsonObject manifest = JsonNode.Parse(raw)?.AsObject() ?? throw new InvalidDataException("manifest.json trống");
        string name = $"{manifest["project_code"]}_{manifest["revision"]}";
        if (Path.GetFileName(folder) != $"_DRAFT_{name}_{id[..12]}")
            throw new InvalidDataException("Đây không phải bản nháp nguyên vẹn: tên thư mục không khớp với manifest.json.");
        var needed = new Dictionary<string, string>();
        foreach ((string key, JsonNode? text) in manifest["confirmations_needed"]?.AsObject() ?? throw new InvalidDataException("Thiếu danh sách xác nhận."))
            needed[key] = text?.ToString() ?? "";
        if (needed.Count == 0)
            throw new InvalidDataException("Danh sách xác nhận đang trống.");
        return new ReleaseDraft(folder, id, name, needed);
    }

    /// <summary>Arguments for issuing this draft. Nothing is filled in here: every answer comes from the person.</summary>
    public (JsonObject Args, List<string> Errors) Approve(string approvedBy, IReadOnlyDictionary<string, string> answers, bool reviewed)
    {
        var errors = new List<string>();
        if (!reviewed)
            errors.Add("Hãy xem mọi file của bản nháp rồi đánh dấu ô xác nhận đã xem.");
        if (string.IsNullOrWhiteSpace(approvedBy))
            errors.Add("Chưa nhập tên người duyệt.");
        var confirmations = new JsonObject();
        int missing = 0;
        foreach (string key in Confirmations.Keys)
        {
            string answer = (answers.GetValueOrDefault(key) ?? "").Trim();
            if (answer.Length < MinAnswer)
                missing++;
            confirmations[key] = answer;
        }
        if (missing > 0)
            errors.Add($"Còn {missing} mục chưa được xác nhận (mỗi mục ít nhất {MinAnswer} ký tự).");
        return (new JsonObject
        {
            ["release_id"] = ReleaseId,
            ["approval"] = new JsonObject { ["approved_by"] = approvedBy.Trim(), ["confirmations"] = confirmations },
        }, errors);
    }
}
