using System.Diagnostics;
using System.IO;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace Agy.AutoCadBridge.Ui;

/// <summary>Result of a tool. Unknown is true if a writing tool may still be running or may have stopped halfway.</summary>
public sealed record ToolReply(bool Ok, JsonObject? Data, string Error, bool Unknown = false);

public interface IToolServer
{
    Task<ToolReply> CallAsync(string tool, JsonObject args, bool writes);
}

/// <summary>
/// Runs the same Python server as the AI client, so the panel has no logic of its own for drawings. The program and the
/// script come from the "autocad-direct" entry of mcp_config.json; both must be full paths. One process per call.
/// </summary>
public sealed class ToolServer(string configPath, TimeSpan timeout) : IToolServer
{
    private static readonly UTF8Encoding Utf8 = new(false);

    /// <summary>
    /// Oldest server the panel may use. An older one ignores options it does not know: with 3.3.0, the preview of a
    /// report table would draw it. So the version is checked before the tool is called.
    /// </summary>
    public static readonly Version MinimumVersion = new(3, 4, 0);

    public static string DefaultConfig =>
        Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), ".gemini", "config", "mcp_config.json");

    public static ProcessStartInfo ReadConfig(string path)
    {
        if (!File.Exists(path))
            throw new InvalidOperationException($"Không tìm thấy {path}. Hãy cài server autocad-direct trước.");
        JsonNode? root;
        try
        {
            root = JsonNode.Parse(File.ReadAllText(path), documentOptions: new JsonDocumentOptions { AllowTrailingCommas = true, CommentHandling = JsonCommentHandling.Skip });
        }
        catch (JsonException)
        {
            throw new InvalidOperationException($"{path} không phải JSON hợp lệ.");
        }
        if (root?["mcpServers"]?["autocad-direct"] is not JsonObject entry)
            throw new InvalidOperationException($"{path} không có mục autocad-direct.");
        string command = entry["command"]?.ToString() ?? "";
        List<string> arguments = entry["args"] is JsonArray list ? [.. list.Select(a => a?.ToString() ?? "")] : [];
        // Full paths only: a bare name such as "python" could start another program found first in the search path.
        if (!Path.IsPathFullyQualified(command) || !File.Exists(command))
            throw new InvalidOperationException("command của autocad-direct phải là đường dẫn đầy đủ tới một chương trình có thật.");
        if (arguments.Count == 0 || !Path.IsPathFullyQualified(arguments[0]) || !File.Exists(arguments[0]))
            throw new InvalidOperationException("args của autocad-direct phải bắt đầu bằng đường dẫn đầy đủ tới file server có thật.");
        var info = new ProcessStartInfo(command)
        {
            WorkingDirectory = Path.GetDirectoryName(arguments[0])!,
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            StandardInputEncoding = Utf8,
            StandardOutputEncoding = Utf8,
            StandardErrorEncoding = Utf8,
        };
        foreach (string argument in arguments)
            info.ArgumentList.Add(argument);
        if (entry["env"] is JsonObject env)
        {
            foreach ((string key, JsonNode? value) in env)
                info.Environment[key] = value?.ToString() ?? "";
        }
        info.Environment["PYTHONUTF8"] = "1";
        info.Environment["PYTHONDONTWRITEBYTECODE"] = "1";
        return info;
    }

    public async Task<ToolReply> CallAsync(string tool, JsonObject args, bool writes)
    {
        ProcessStartInfo info;
        try
        {
            info = ReadConfig(configPath);
        }
        catch (Exception ex) when (ex is InvalidOperationException or IOException or UnauthorizedAccessException)
        {
            return new ToolReply(false, null, ex.Message);
        }

        Process process;
        try
        {
            process = await Task.Run(() => Process.Start(info)).ConfigureAwait(false) ?? throw new InvalidOperationException("no process");
        }
        catch (Exception ex)
        {
            return new ToolReply(false, null, $"Không chạy được server: {ex.Message}");
        }

        using (process)
        {
            Task<string> errors = process.StandardError.ReadToEndAsync();
            bool sent = false;
            try
            {
                using var limit = new CancellationTokenSource(timeout);
                await SendAsync(process, Request(1, "initialize", []), limit.Token).ConfigureAwait(false);
                string? hello = await process.StandardOutput.ReadLineAsync(limit.Token).AsTask()
                    .WaitAsync(TimeSpan.FromSeconds(30), limit.Token).ConfigureAwait(false);
                if (VersionError(hello) is { } wrong)
                {
                    Kill(process);
                    return new ToolReply(false, null, wrong);
                }
                sent = true;  // from here on, a writing tool may have started
                await SendAsync(process, Request(2, "tools/call", new JsonObject { ["name"] = tool, ["arguments"] = args.DeepClone() }), limit.Token).ConfigureAwait(false);
                process.StandardInput.Close();
                string output = await process.StandardOutput.ReadToEndAsync(limit.Token).ConfigureAwait(false);
                await process.WaitForExitAsync(limit.Token).ConfigureAwait(false);
                return ReadReply(output) ?? new ToolReply(false, null, $"Server đã dừng mà không trả lời. {Tail(await errors.ConfigureAwait(false))}", writes);
            }
            catch (Exception ex) when (!sent)
            {
                Kill(process);
                return new ToolReply(false, null, $"Server không sẵn sàng, chưa gọi tool nào: {ex.Message}");
            }
            catch (OperationCanceledException)
            {
                // A writing tool is left alone: stopping it halfway could leave a half-finished change.
                if (!writes)
                    Kill(process);
                return new ToolReply(false, null, writes ? "Tool chưa xong sau thời gian chờ và có thể vẫn đang chạy." : "Tool chưa xong sau thời gian chờ nên đã bị dừng.", writes);
            }
            catch (Exception ex) when (ex is IOException or JsonException or InvalidOperationException)
            {
                return new ToolReply(false, null, $"Không đọc được kết quả: {ex.Message}", writes);
            }
        }
    }

    private static async Task SendAsync(Process process, string line, CancellationToken ct)
    {
        await process.StandardInput.WriteAsync((line + "\n").AsMemory(), ct).ConfigureAwait(false);
        await process.StandardInput.FlushAsync(ct).ConfigureAwait(false);
    }

    /// <summary>Why this reply to "initialize" is not from a suitable server, or null.</summary>
    public static string? VersionError(string? hello)
    {
        JsonObject? info = null;
        try
        {
            info = ((JsonNode.Parse(hello ?? "") as JsonObject)?["result"] as JsonObject)?["serverInfo"] as JsonObject;
        }
        catch (JsonException)
        {
            // not a server reply
        }
        string version = info?["version"]?.ToString() ?? "";
        if (info?["name"]?.ToString() != "autocad-direct" || !Version.TryParse(version, out Version? found))
            return "Chương trình trong mục autocad-direct không trả lời như server tool. Chưa gọi tool nào.";
        return found < MinimumVersion
            ? $"Server tool {version} đã cũ; bảng này cần từ {MinimumVersion}. Hãy cập nhật server. Chưa gọi tool nào." : null;
    }

    private static string Request(int id, string method, JsonObject parameters) =>
        new JsonObject { ["jsonrpc"] = "2.0", ["id"] = id, ["method"] = method, ["params"] = parameters }.ToJsonString();

    private static string Tail(string text) => text.Length <= 400 ? text.Trim() : text[^400..].Trim();

    private static void Kill(Process process)
    {
        try { process.Kill(entireProcessTree: true); }
        catch (Exception ex) when (ex is InvalidOperationException or System.ComponentModel.Win32Exception) { }
    }

    /// <summary>The reply to request 2, or null if there is none.</summary>
    public static ToolReply? ReadReply(string output)
    {
        foreach (string line in output.Split('\n', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries))
        {
            if (JsonNode.Parse(line) is not JsonObject reply || reply["id"]?.ToString() != "2")
                continue;
            if (reply["error"] is JsonNode error)
                return new ToolReply(false, null, error["message"]?.ToString() ?? error.ToJsonString());
            string text = reply["result"]?["content"]?[0]?["text"]?.ToString() ?? "";
            if (reply["result"]?["isError"]?.GetValue<bool>() != false)
            {
                string message = text.StartsWith("Error: ", StringComparison.Ordinal) ? text[7..] : text;
                return new ToolReply(false, null, message, IsUnknown(message));
            }
            return new ToolReply(true, JsonNode.Parse(text) as JsonObject ?? new JsonObject { ["result"] = text }, "");
        }
        return null;
    }

    public static bool IsUnknown(string message) =>
        message.Contains("STATE UNKNOWN", StringComparison.Ordinal) || message.Contains("ROLLBACK INCOMPLETE", StringComparison.Ordinal);
}
