using System.IO;
using System.Text.Json.Nodes;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;
using Agy.AutoCadBridge.Ui;

namespace Agy.AutoCadBridge.Tests;

/// <summary>Tests of the panel without AutoCAD: the buttons are really clicked, the server is simulated.</summary>
internal static class UiTests
{
    private sealed class FakeServer : IToolServer
    {
        public readonly List<(string Tool, JsonObject Args, bool Writes)> Calls = [];
        public Func<string, JsonObject, ToolReply> Reply = (_, _) => new ToolReply(true, new JsonObject { ["dry_run"] = true }, "");
        public TaskCompletionSource? Gate;

        public async Task<ToolReply> CallAsync(string tool, JsonObject args, bool writes)
        {
            Calls.Add((tool, (JsonObject)args.DeepClone(), writes));
            if (Gate is { } gate)
                await gate.Task.ConfigureAwait(false);
            await Task.Delay(5).ConfigureAwait(false);  // the reply comes from another thread, as in AutoCAD
            return Reply(tool, args);
        }
    }

    private sealed class FakeHost : IPanelHost
    {
        public string? Busy, Handle = "2AB", Manifest;
        public string Drawing = "A";
        public List<string> Opened = [];
        public string? BusyReason() => Busy;
        public string DrawingKey() => Drawing;
        public string DrawingName() => "04_DEMO-EL-SCH-Power.dwg";
        public string? SelectedHandle() => Handle;
        public string? ChooseManifest() => Manifest;
        public void OpenFolder(string path) => Opened.Add(path);
    }

    private sealed class Rig
    {
        public readonly FakeServer Server = new();
        public readonly FakeHost Host = new();
        public readonly UiCatalog Catalog = UiCatalog.Load();
        public readonly ToolPanel Panel;

        public Rig(PanelTheme? theme = null)
        {
            Panel = new ToolPanel(Catalog, Server, Host, theme ?? PanelTheme.Dark);
            Layout();
        }

        public void Layout(double height = 900)
        {
            Panel.Measure(new Size(400, height));
            Panel.Arrange(new Rect(0, 0, 400, height));
            Panel.UpdateLayout();
        }

        public IEnumerable<T> All<T>() where T : DependencyObject => Find<T>(Panel);

        public string Text => string.Join("\n", All<TextBlock>().Select(t => t.Text).Concat(All<TextBox>().Select(t => t.Text)));

        public Button? Button(string name) => All<Button>().FirstOrDefault(b => AutomationProperties.GetName(b) == name);

        public void Click(string name)
        {
            Layout();
            Button button = Button(name) ?? throw new InvalidOperationException($"no button: {name}");
            if (!button.IsEnabled)
                throw new InvalidOperationException($"disabled: {name}");
            button.RaiseEvent(new RoutedEventArgs(ButtonBase.ClickEvent));
            if (Server.Gate is null)
                Wait(() => !Panel.IsRunning);
            Layout();
        }

        public void Fill(string name, string value)
        {
            Layout();
            foreach (Control control in All<Control>().Where(c => AutomationProperties.GetName(c) == name))
            {
                if (control is TextBox box)
                    box.Text = value;
                else if (control is ComboBox combo)
                    combo.SelectedItem = combo.Items.OfType<ComboBoxItem>().First(i => (string)i.Tag == value);
                else
                    continue;
                return;
            }
            throw new InvalidOperationException($"no field: {name}");
        }

        private static IEnumerable<T> Find<T>(DependencyObject root) where T : DependencyObject
        {
            for (int i = 0; i < VisualTreeHelper.GetChildrenCount(root); i++)
            {
                DependencyObject child = VisualTreeHelper.GetChild(root, i);
                if (child is T match)
                    yield return match;
                foreach (T inner in Find<T>(child))
                    yield return inner;
            }
        }
    }

    private static void Wait(Func<bool> until)
    {
        DateTime end = DateTime.UtcNow.AddSeconds(10);
        do
        {
            var frame = new DispatcherFrame();
            Dispatcher.CurrentDispatcher.BeginInvoke(DispatcherPriority.Background, () => frame.Continue = false);
            Dispatcher.PushFrame(frame);
            if (DateTime.UtcNow > end)
                throw new TimeoutException("the panel did not finish");
            Thread.Sleep(2);
        }
        while (!until());
    }

    private const string ApplyText = "Áp dụng đúng bản xem trước", Confirm = "Xác nhận và thực hiện";

    private static void FillSignals(Rig rig) => rig.Panel.ShowAction("signals");

    private static IEnumerable<(string Name, Func<bool> Run)> Tests()
    {
        yield return ("numbers: comma and point are equal, thousands separators are refused", () =>
        {
            bool Refused(string text)
            {
                try { UiCatalog.ParseNumber(text); return false; }
                catch (FormatException) { return true; }
            }
            return UiCatalog.ParseNumber("2,5") == 2.5 && UiCatalog.ParseNumber("2.5") == 2.5 && UiCatalog.ParseNumber("-40") == -40
                && new[] { "1.000", "1,000", "1.000,5", "1 000", "abc", "", "1e5", "NaN", "Infinity" }.All(Refused);
        });

        yield return ("form values become tool arguments", () =>
        {
            UiCatalog catalog = UiCatalog.Load();
            UiAction Get(string id) => catalog.Actions.First(a => a.Id == id);
            (JsonObject move, _) = UiCatalog.BuildArgs(Get("wire_move"), new Dictionary<string, string>
                { ["from_layer"] = "A", ["to_layer"] = " B ", ["wire_numbers"] = "0401, 0402;0403", ["size_source"] = "x" });
            (JsonObject size, _) = UiCatalog.BuildArgs(Get("footprints"), new Dictionary<string, string>
                { ["enclosure_size.width_mm"] = "800", ["enclosure_size.height_mm"] = "1200", ["enclosure_size.plate_width_mm"] = "740,5", ["enclosure_size.plate_height_mm"] = "1140" });
            (JsonObject table, _) = UiCatalog.BuildArgs(Get("report_table"), new Dictionary<string, string> { ["report_type"] = "BOM", ["insert"] = "25,5; 150", ["first_row"] = "2" });
            (_, List<string> missing) = UiCatalog.BuildArgs(Get("dol"), new Dictionary<string, string>());
            (_, List<string> none) = UiCatalog.BuildArgs(Get("edit_component"), new Dictionary<string, string> { ["handle"] = "1" });
            (_, List<string> bad) = UiCatalog.BuildArgs(Get("report_table"), new Dictionary<string, string> { ["report_type"] = "BOM", ["insert"] = "25, 150" });
            return move.ToJsonString() == """{"action":"move","from_layer":"A","to_layer":"B","wire_numbers":["0401","0402","0403"],"size_source":"x"}"""
                && size["enclosure_size"]!["plate_width_mm"]!.GetValue<double>() == 740.5
                && table.ToJsonString() == """{"report_type":"BOM","insert":[25.5,150],"first_row":2}"""
                && missing.Count == 9 && none.Count == 1 && bad.Count == 1;
        });

        yield return ("a read action runs once and never writes", () =>
        {
            var rig = new Rig();
            rig.Server.Reply = (_, _) => new ToolReply(true, new JsonObject { ["ready"] = true, ["errors"] = new JsonArray() }, "");
            rig.Panel.ShowAction("preflight");
            rig.Click("Chạy");
            return rig.Server.Calls is [("acade_preflight", _, false)] && rig.Text.Contains("Kiểm tra đạt.");
        });

        yield return ("apply needs a preview, a confirmation and the same data", () =>
        {
            var rig = new Rig();
            FillSignals(rig);
            rig.Layout();
            bool disabledFirst = !rig.Button(ApplyText)!.IsEnabled;
            rig.Click("Xem trước");
            rig.Click(ApplyText);
            bool asked = rig.Server.Calls.Count == 1 && rig.Text.Contains("sẽ được sửa và LƯU");
            rig.Click("Hủy");
            bool cancelled = rig.Server.Calls.Count == 1 && rig.Button(ApplyText)!.IsEnabled;
            rig.Click(ApplyText);
            rig.Server.Reply = (_, _) => new ToolReply(true, new JsonObject { ["dry_run"] = false }, "");
            rig.Click(Confirm);
            return disabledFirst && asked && cancelled && rig.Server.Calls.Count == 2
                && !rig.Server.Calls[0].Writes && rig.Server.Calls[0].Args["dry_run"]!.GetValue<bool>()
                && rig.Server.Calls[1].Writes && !rig.Server.Calls[1].Args["dry_run"]!.GetValue<bool>()
                && !rig.Button(ApplyText)!.IsEnabled;
        });

        yield return ("another drawing makes the preview invalid", () =>
        {
            var rig = new Rig();
            FillSignals(rig);
            rig.Click("Xem trước");
            rig.Click(ApplyText);
            rig.Host.Drawing = "B";
            rig.Click(Confirm);
            return rig.Server.Calls.Count == 1 && rig.Text.Contains("xem trước lại") && !rig.Button(ApplyText)!.IsEnabled;
        });

        yield return ("a changed field makes the preview invalid", () =>
        {
            var rig = new Rig();
            rig.Panel.ShowAction("cable_assign");
            rig.Fill("cable", "-W1");
            rig.Fill("cat", "1119404");
            rig.Click("Xem trước");
            bool before = rig.Button(ApplyText)!.IsEnabled;
            rig.Fill("cat", "1119504");
            rig.Layout();
            return before && !rig.Button(ApplyText)!.IsEnabled;
        });

        yield return ("a failed or unclear preview cannot be applied", () =>
        {
            foreach (ToolReply reply in new[] { new ToolReply(false, null, "refused"), new ToolReply(true, new JsonObject(), ""), new ToolReply(true, new JsonObject { ["dry_run"] = false }, "") })
            {
                var rig = new Rig();
                rig.Server.Reply = (_, _) => reply;
                FillSignals(rig);
                rig.Click("Xem trước");
                if (rig.Button(ApplyText)!.IsEnabled)
                    return false;
            }
            return true;
        });

        yield return ("the position from the preview is used when it is applied", () =>
        {
            var rig = new Rig();
            rig.Server.Reply = (_, _) => new ToolReply(true, new JsonObject { ["dry_run"] = true, ["origin_x"] = 120.0 }, "");
            rig.Panel.ShowAction("safety");
            rig.Fill("estop_tag", "-S1");
            rig.Fill("safety_tag", "-K_SAF1");
            rig.Click("Xem trước");
            rig.Click(ApplyText);
            rig.Click(Confirm);
            return rig.Server.Calls[0].Args["origin_x"] is null && rig.Server.Calls[1].Args["origin_x"]!.GetValue<double>() == 120;
        });

        yield return ("an action without a preview asks first", () =>
        {
            var rig = new Rig();
            rig.Panel.ShowAction("update_all");
            rig.Click("Thực hiện…");
            bool waiting = rig.Server.Calls.Count == 0 && rig.Text.Contains("MỌI TRANG");
            rig.Click(Confirm);
            return waiting && rig.Server.Calls is [("acade_run_reports_and_retag", var args, true)] && args["all_sheets"]!.GetValue<bool>();
        });

        yield return ("nothing starts while AutoCAD runs a command", () =>
        {
            var rig = new Rig();
            rig.Host.Busy = "AutoCAD đang chạy một lệnh.";
            FillSignals(rig);
            rig.Click("Xem trước");
            rig.Panel.ShowAction("update_all");
            rig.Click("Thực hiện…");
            rig.Click(Confirm);
            return rig.Server.Calls.Count == 0 && rig.Text.Contains("đang chạy một lệnh");
        });

        yield return ("only one tool runs at a time, and its page stays open", () =>
        {
            var rig = new Rig();
            rig.Server.Gate = new TaskCompletionSource();
            rig.Panel.ShowAction("preflight");
            rig.Click("Chạy");
            rig.Panel.ShowGroup("release");
            rig.Panel.ShowAction("signals");
            rig.Panel.SetTheme(PanelTheme.Light);
            rig.Layout();
            bool stays = rig.Panel.IsRunning && rig.Text.Contains("Kiểm tra trước khi vẽ") && !rig.Button("Chạy")!.IsEnabled;
            Wait(() => rig.Server.Calls.Count == 1);
            rig.Server.Gate.SetResult();
            Wait(() => !rig.Panel.IsRunning);
            rig.Layout();
            return stays && rig.Server.Calls.Count == 1 && rig.Button("Chạy")!.IsEnabled;
        });

        yield return ("an unknown state is never shown as a normal error", () =>
        {
            var rig = new Rig();
            rig.Panel.ShowAction("update_sheet");
            rig.Server.Reply = (_, _) => new ToolReply(false, null, "x [STATE UNKNOWN: ...]", true);
            rig.Click("Thực hiện…");
            rig.Click(Confirm);
            bool unknown = rig.Text.Contains("KHÔNG LƯU và không chạy lại");
            rig.Server.Reply = (_, _) => new ToolReply(false, null, "failed");
            rig.Click("Thực hiện…");
            rig.Click(Confirm);
            bool maybe = rig.Text.Contains("có thể đã thay đổi");
            rig.Server.Reply = (_, _) => new ToolReply(false, null, "failed [rolled back]");
            rig.Click("Thực hiện…");
            rig.Click(Confirm);
            return unknown && maybe && !rig.Text.Contains("có thể đã thay đổi");
        });

        yield return ("a finished call is not shown as a passed check", () =>
        {
            (ResultLevel Level, string) V(string json, string phase = "read") => ResultView.Verdict(JsonNode.Parse(json)!.AsObject(), phase);
            return V("""{"rows":[]}""").Level == ResultLevel.Info
                && V("""{"passed":true}""").Level == ResultLevel.Good
                && V("""{"passed":true,"engineer_review":["x"]}""").Level == ResultLevel.Warning
                && V("""{"allowed":true,"confirmations_needed":{"a":"b"}}""").Level == ResultLevel.Warning
                && V("""{"passed":false}""").Level == ResultLevel.Bad
                && V("""{"ready":true,"ok":false}""").Level == ResultLevel.Bad
                && V("""{"issues":[{"a":1}]}""").Level == ResultLevel.Warning
                && V("""{"stale":["x"],"rows":[]}""").Level == ResultLevel.Warning
                && V("""{"wire_types":[{"a":1}],"missing_data":["PWR_N_BU_4"],"problems":[]}""").Level == ResultLevel.Warning
                && V("""{"missing_data":[],"problems":[{"layer":"X"}]}""").Level == ResultLevel.Warning
                && V("""{"outdated":["h=1"]}""").Level == ResultLevel.Warning
                && V("""{"drawing_in_project":false}""").Level == ResultLevel.Warning
                && V("""{"drawing_in_project":true,"missing_data":[],"problems":[],"outdated":[]}""").Level == ResultLevel.Info
                && V("""{"allowed":false}""", "approve").Level == ResultLevel.Bad
                && V("""{"dry_run":true}""", "preview").Level == ResultLevel.Info
                && V("""{"dry_run":true,"engineer_review":["x"]}""", "preview").Level == ResultLevel.Warning;
        });

        yield return ("the selected object fills the handle", () =>
        {
            var rig = new Rig();
            rig.Panel.ShowAction("edit_component");
            rig.Click("Lấy từ bản vẽ");
            bool filled = rig.All<TextBox>().Any(b => b.Text == "2AB");
            rig.Host.Handle = null;
            rig.Click("Lấy từ bản vẽ");
            bool warned = rig.Text.Contains("chọn đúng một ký hiệu");
            rig.Host.Handle = "3C4";
            rig.Click("Lấy từ bản vẽ");
            return filled && warned && rig.All<TextBox>().Any(b => b.Text == "3C4") && !rig.Text.Contains("chọn đúng một ký hiệu");
        });

        yield return ("a release needs every answer, the name, the review and a confirmation", () => WithDraft((rig, draft) =>
        {
            rig.Panel.ShowAction("release_issue");
            rig.Click("Mở bản nháp (manifest.json)…");
            List<TextBox> Boxes() => [.. rig.All<TextBox>().Where(b => AutomationProperties.GetName(b) is "approved_by" or "manual:safety" or "pin:=A-H1")];
            bool empty = Boxes().Count == 3 && Boxes().All(b => b.Text == "");  // nothing is filled in
            rig.Click("Phát hành…");
            bool refused = rig.Text.Contains("2 mục") && rig.Text.Contains("người duyệt") && rig.Text.Contains("đã xem");
            rig.Fill("manual:safety", "An, report 12");
            rig.Fill("pin:=A-H1", "ok");
            rig.Fill("approved_by", "Chi Le");
            rig.All<CheckBox>().First(c => AutomationProperties.GetName(c) == "Đã xem bản nháp").IsChecked = true;
            rig.Click("Phát hành…");
            bool one = rig.Text.Contains("Còn 1 mục") && rig.Server.Calls.Count == 0;
            rig.Fill("pin:=A-H1", "An, datasheet p. 3");
            rig.Click("Phát hành…");
            bool asked = rig.Server.Calls.Count == 0 && rig.Text.Contains("DEMO_R00");
            rig.Server.Reply = (_, _) => new ToolReply(true, new JsonObject { ["allowed"] = true, ["issued"] = draft }, "");
            rig.Click(Confirm);
            JsonObject sent = rig.Server.Calls.Single().Args;
            bool right = sent["action"]!.ToString() == "issue" && sent["release_id"]!.ToString().Length == 64
                && sent["approval"]!["approved_by"]!.ToString() == "Chi Le"
                && sent["approval"]!["confirmations"]!.AsObject().Count == 2;
            rig.Panel.ShowAction("release_issue");  // answers are not remembered
            rig.Click("Mở bản nháp (manifest.json)…");
            return empty && refused && one && asked && right && Boxes().All(b => b.Text == "");
        }));

        yield return ("a changed manifest is not accepted as a draft", () => WithDraft((rig, draft) =>
        {
            File.AppendAllText(Path.Combine(draft, "manifest.json"), " ");
            rig.Panel.ShowAction("release_issue");
            rig.Click("Mở bản nháp (manifest.json)…");
            return rig.Text.Contains("không phải bản nháp nguyên vẹn") && rig.Button("Phát hành…") is null;
        }));

        yield return ("unknown confirmations keep their text", () =>
            ToolPanel.ConfirmationText("manual:new", "check this") == "check this *"
            && ToolPanel.ConfirmationText("other", "text") == "text *"
            && ToolPanel.ConfirmationText("review:-W1: EMC", "-W1: EMC").Contains("-W1: EMC")
            && ToolPanel.ConfirmationText("source:SIEMENS X:1", "").Contains("SIEMENS X:1"));

        yield return ("names keep their underscore", () =>
        {
            var rig = new Rig();
            rig.Server.Reply = (_, _) => new ToolReply(true, JsonNode.Parse("""{"some_new_list":["a"],"missing_data":["PWR_N_BU_4"]}""")!.AsObject(), "");
            rig.Panel.ShowAction("wire_types");
            rig.Click("Chạy");
            return rig.Text.Contains("some_new_list (1)") && rig.Text.Contains("Thiếu dữ liệu (1)") && rig.Text.Contains("Có vấn đề")
                && !rig.All<AccessText>().Any();
        });

        yield return ("tables show odd column names and missing cells", () =>
        {
            System.Data.DataTable table = ResultView.ToTable(JsonNode.Parse("""[{"a.b":"1","x[0]":null},{"c":true}]""")!.AsArray());
            return table.Columns.Count == 3 && table.Rows.Count == 2 && (string)table.Rows[0]["a.b"] == "1" && (string)table.Rows[1]["c"] == "true";
        });

        yield return ("the server entry must use full paths", () => WithFolder(folder =>
        {
            string config = Path.Combine(folder, "c.json"), exe = Environment.ProcessPath!, script = Path.Combine(folder, "s s.py");
            File.WriteAllText(script, "");
            bool Refused(string json)
            {
                File.WriteAllText(config, json);
                try { ToolServer.ReadConfig(config); return false; }
                catch (InvalidOperationException) { return true; }
            }
            string Entry(string command, params string[] args) => new JsonObject { ["mcpServers"] = new JsonObject { ["autocad-direct"] = new JsonObject
                { ["command"] = command, ["args"] = new JsonArray([.. args.Select(a => (JsonNode?)JsonValue.Create(a))]), ["env"] = new JsonObject { ["X_TEST"] = "1" } } } }.ToJsonString();
            bool bad = Refused("{") && Refused("{}") && Refused(Entry("python", script)) && Refused(Entry(exe, "s.py")) && Refused(Entry(exe))
                && Refused(Entry(Path.Combine(folder, "none.exe"), script)) && Refused(Entry(exe, Path.Combine(folder, "none.py")));
            File.WriteAllText(config, Entry(exe, script));
            System.Diagnostics.ProcessStartInfo info = ToolServer.ReadConfig(config);
            return bad && info.FileName == exe && info.ArgumentList.Single() == script && !info.UseShellExecute && info.Environment["X_TEST"] == "1";
        }));

        yield return ("only a suitable server is used", () =>
        {
            string Hello(string name, string version) => new JsonObject { ["id"] = 1, ["result"] = new JsonObject
                { ["serverInfo"] = new JsonObject { ["name"] = name, ["version"] = version } } }.ToJsonString();
            string?[] bad = [Hello("autocad-direct", "3.3.0"), Hello("autocad-direct", "3.3.9"), Hello("autocad-direct", ""),
                Hello("other", "9.0.0"), "{}", "[]", "1", "x", "", null];
            return new[] { "3.4.0", "3.4.1", "3.10.0", "4.0.0" }.All(v => ToolServer.VersionError(Hello("autocad-direct", v)) is null)
                && bad.All(h => ToolServer.VersionError(h) is not null);
        });

        yield return ("server replies are read correctly", () =>
        {
            string Reply(string text, string error) => "{\"id\":1,\"result\":{}}\n{\"id\":2,\"result\":{\"content\":[{\"text\":" + JsonValue.Create(text)!.ToJsonString() + "}]" + error + "}}\n";
            ToolReply good = ToolServer.ReadReply(Reply("{\"a\":\"Tủ điện\"}", ",\"isError\":false"))!;
            ToolReply bad = ToolServer.ReadReply(Reply("Error: no [ROLLBACK INCOMPLETE: x]", ",\"isError\":true"))!;
            ToolReply unclear = ToolServer.ReadReply(Reply("{}", ""))!;
            ToolReply rpc = ToolServer.ReadReply("{\"id\":2,\"error\":{\"message\":\"m\"}}")!;
            return good.Ok && good.Data!["a"]!.ToString() == "Tủ điện" && bad is { Ok: false, Unknown: true } && !bad.Error.StartsWith("Error")
                && !unclear.Ok && rpc is { Ok: false, Error: "m" } && ToolServer.ReadReply("{\"id\":1}") is null;
        });

        yield return ("no reply or a timeout of a writing tool is an unknown state", () => WithFolder(folder =>
        {
            string config = Path.Combine(folder, "c.json"), called = Path.Combine(folder, "called");
            ToolReply Call(string file, string body, bool writes, double seconds, string version = "3.4.0")
            {
                // A script stands in for the server: it answers "initialize" and leaves a file if it gets a tool call.
                string hello = "{'id':1,'result':{'serverInfo':{'name':'autocad-direct','version':'" + version + "'}}}";
                string start = $"""
                    x = WScript.StdIn.ReadLine
                    WScript.StdOut.WriteLine Replace("{hello}", "'", Chr(34))
                    x = WScript.StdIn.ReadLine
                    If Len(x) > 0 Then CreateObject("Scripting.FileSystemObject").CreateTextFile("{called}").Close

                    """;
                File.Delete(called);
                string script = Path.Combine(folder, file);
                File.WriteAllText(script, start + body);
                File.WriteAllText(config, new JsonObject { ["mcpServers"] = new JsonObject { ["autocad-direct"] = new JsonObject
                    { ["command"] = Path.Combine(Environment.SystemDirectory, "wscript.exe").Replace("wscript", "cscript"),
                      ["args"] = new JsonArray(script, "//Nologo", "//B") } } }.ToJsonString());
                return Task.Run(() => new ToolServer(config, TimeSpan.FromSeconds(seconds)).CallAsync("t", [], writes)).Result;
            }
            ToolReply silent = Call("a.vbs", "x = 1", true, 10), silentRead = Call("a.vbs", "x = 1", false, 10);
            bool wasCalled = File.Exists(called);
            ToolReply slow = Call("b.vbs", "WScript.Sleep 3500", true, 2);
            Thread.Sleep(2500);  // the writing script is left alone and ends by itself
            ToolReply slowRead = Call("c.vbs", "WScript.Sleep 60000", false, 2);
            ToolReply old = Call("d.vbs", "x = 1", true, 10, "3.3.0");
            Thread.Sleep(300);
            return wasCalled && !File.Exists(called) && old is { Ok: false, Unknown: false } && old.Error.Contains("3.3.0") && silent is { Ok: false, Unknown: true } && silentRead is { Ok: false, Unknown: false }
                && slow is { Ok: false, Unknown: true } && slowRead is { Ok: false, Unknown: false };
        }));
    }

    private static bool WithFolder(Func<string, bool> run)
    {
        string folder = Directory.CreateTempSubdirectory("agy_ui_").FullName;
        try { return run(folder); }
        finally { Directory.Delete(folder, true); }
    }

    private static string WriteDraft(string folder, JsonObject confirmations)
    {
        byte[] manifest = System.Text.Encoding.UTF8.GetBytes(new JsonObject
            { ["project_code"] = "DEMO", ["revision"] = "R00", ["confirmations_needed"] = confirmations }.ToJsonString());
        string id = Convert.ToHexStringLower(System.Security.Cryptography.SHA256.HashData(manifest));
        string draft = Directory.CreateDirectory(Path.Combine(folder, $"_DRAFT_DEMO_R00_{id[..12]}")).FullName;
        File.WriteAllBytes(Path.Combine(draft, "manifest.json"), manifest);
        return draft;
    }

    private static bool WithDraft(Func<Rig, string, bool> run) => WithFolder(folder =>
    {
        string draft = WriteDraft(folder, new JsonObject { ["manual:safety"] = "safety", ["pin:=A-H1"] = "pin" });
        var rig = new Rig();
        rig.Host.Manifest = Path.Combine(draft, "manifest.json");
        return run(rig, draft);
    });

    // ---- Pictures

    private static void Save(Rig rig, string path, double height)
    {
        rig.Layout(height);
        Wait(() => true);
        rig.Layout(height);
        var bitmap = new RenderTargetBitmap(400, (int)height, 96, 96, PixelFormats.Pbgra32);
        bitmap.Render(rig.Panel);
        var encoder = new PngBitmapEncoder();
        encoder.Frames.Add(BitmapFrame.Create(bitmap));
        using FileStream file = File.Create(path);
        encoder.Save(file);
    }

    private static void Render(string folder)
    {
        Directory.CreateDirectory(folder);
        string At(string name) => Path.Combine(folder, name + ".png");
        foreach ((string name, PanelTheme theme) in new[] { ("dark", PanelTheme.Dark), ("light", PanelTheme.Light) })
        {
            var home = new Rig(theme);
            home.Panel.ShowGroup("draw");
            Save(home, At($"1_group_{name}"), 820);

            var form = new Rig(theme);
            form.Server.Reply = (_, _) => new ToolReply(true, JsonNode.Parse("""
                {"dry_run":true,"cable":"-W1","before":{"CAT":""},"after":{"CAT":"1119404"},"engineer_review":["-W1: cáp không có màn chắn"],
                 "wires":[{"WIRENO":"0402","CORE":"1"},{"WIRENO":"0404","CORE":"2"},{"WIRENO":"PE","CORE":"GNYE"}]}
                """)!.AsObject(), "");
            form.Panel.ShowAction("cable_assign");
            form.Fill("cable", "-W1");
            form.Fill("cat", "1119404");
            form.Click("Xem trước");
            Save(form, At($"2_preview_{name}"), 900);

            var query = new Rig(theme);
            query.Server.Reply = (_, _) => new ToolReply(true, JsonNode.Parse("""
                {"project":"F:/CAD/Demo/Demo.wdp","what":"components","total":2,"stale":["04_DEMO: the from/to list is older than the sheet"],
                 "rows":[{"TAGNAME":"K1","MFG":"SIEMENS","CAT":"3RT2026-1BB40","LOC":"+MAIN_PNL"},{"TAGNAME":"H1","MFG":"SIEMENS","CAT":"3SU1152-6AA20-1AA0","LOC":"+DOOR"}]}
                """)!.AsObject(), "");
            query.Panel.ShowAction("query");
            query.Click("Chạy");
            Save(query, At($"3_query_{name}"), 820);

            WithFolder(tmp =>
            {
                string draft = WriteDraft(tmp, new JsonObject
                    { ["manual:drawings"] = "", ["manual:safety"] = "", ["pin:=T1+DOOR-H1"] = "", ["source:SIEMENS 3SU1152-6AA20-1AA0"] = "" });
                var approve = new Rig(theme);
                approve.Host.Manifest = Path.Combine(draft, "manifest.json");
                approve.Panel.ShowAction("release_issue");
                approve.Click("Mở bản nháp (manifest.json)…");
                approve.Click("Phát hành…");
                Save(approve, At($"4_approve_{name}"), 980);
                return true;
            });
        }
        var gate = new Rig();
        gate.Server.Reply = (_, _) => new ToolReply(true, JsonNode.Parse("""
            {"passed":false,"counts":{"terminal_issues":4,"placeholder_blocks":1},"engineer_review":["-W2: kiểm tra EMC"],
             "samples":{"terminal_issues":[{"terminal":"PE","issue":"no part number"}]}}
            """)!.AsObject(), "");
        gate.Panel.ShowAction("gatekeeper");
        gate.Click("Chạy");
        Save(gate, At("5_gatekeeper"), 620);

        var ask = new Rig();
        ask.Panel.ShowAction("update_all");
        ask.Click("Thực hiện…");
        Save(ask, At("6_confirm"), 460);

        var error = new Rig();
        error.Server.Reply = (_, _) => new ToolReply(false, null, "AutoCAD started the command but has not finished it. [STATE UNKNOWN: do not save this drawing, check it first]", true);
        error.Panel.ShowAction("update_sheet");
        error.Click("Thực hiện…");
        error.Click(Confirm);
        Save(error, At("7_unknown"), 560);

        var dol = new Rig();
        dol.Panel.ShowAction("dol");
        dol.Click("Xem trước");
        Save(dol, At("8_form_errors"), 1500);
    }

    public static int Run(string? renderFolder)
    {
        int failed = 0;
        var thread = new Thread(() =>
        {
            foreach ((string name, Func<bool> run) in Tests())
            {
                bool ok;
                string note = "";
                try { ok = run(); }
                catch (Exception ex) { ok = false; note = $" ({ex.GetType().Name}: {ex.Message})"; }
                if (!ok)
                    failed++;
                Console.WriteLine($"{(ok ? "PASS" : "FAIL")} {name}{note}");
            }
            if (renderFolder is not null)
            {
                Render(renderFolder);
                Console.WriteLine("pictures: " + renderFolder);
            }
        });
        thread.SetApartmentState(ApartmentState.STA);
        thread.Start();
        thread.Join();
        return failed;
    }
}
