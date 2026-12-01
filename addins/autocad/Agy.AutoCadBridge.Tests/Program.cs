using Agy.AutoCadBridge;

int failed = 0;

async Task Test(string name, Func<Task<bool>> run)
{
    bool ok;
    string note = "";
    try { ok = await run(); }
    catch (Exception ex) { ok = false; note = $" ({ex.GetType().Name}: {ex.Message})"; }
    if (!ok) failed++;
    Console.WriteLine($"{(ok ? "PASS" : "FAIL")} {name}{note}");
}

// What the AutoLISP loop in AutoCAD does.
static string? Fetch(LispQueue queue, string id)
{
    string text = "";
    int i = 0;
    while (queue.Part(id, i) is { } part) { text += part; i++; }
    return i > 0 ? text : null;
}

static async Task<string> TimeoutText(LispQueue queue, string id)
{
    try { return "NO TIMEOUT: " + await queue.WaitAsync(id, 30, default); }
    catch (TimeoutException ex) { return ex.Message; }
}

await Test("the text is unchanged, whatever its length", () =>
{
    foreach (int length in new[] { 1, LispQueue.PartLength - 9, LispQueue.PartLength, LispQueue.PartLength * 40 + 7 })
    {
        var queue = new LispQueue();
        string expression = new('x', length);
        if (Fetch(queue, queue.Add(expression)) != "(progn " + expression + "\n)") return Task.FromResult(false);
    }
    return Task.FromResult(true);
});

await Test("Vietnamese text and surrogate pairs are not broken", () =>
{
    // An odd offset puts the pair across the border between two pieces.
    string text = new string('a', LispQueue.PartLength - 1) + "\U0001F50C" + "Tủ điện động lực";
    List<string> parts = LispQueue.Split(text);
    bool whole = parts.All(p => !char.IsHighSurrogate(p[^1]) && !char.IsLowSurrogate(p[0]));
    return Task.FromResult(whole && string.Concat(parts) == text && parts.All(p => p.Length <= LispQueue.PartLength));
});

await Test("a result only reaches its own request", async () =>
{
    var queue = new LispQueue();
    string a = queue.Add("a"), b = queue.Add("b");
    Fetch(queue, a);
    Fetch(queue, b);
    Task<string> waitA = queue.WaitAsync(a, 2000, default), waitB = queue.WaitAsync(b, 2000, default);
    return queue.Complete(b, "result B") && queue.Complete(a, "result A")
        && await waitA == "result A" && await waitB == "result B" && queue.Count == 0;
});

await Test("a request that timed out before it started never runs", async () =>
{
    var queue = new LispQueue();
    string id = queue.Add("(erase everything)");
    string error = await TimeoutText(queue, id);
    return error.Contains("will not run later") && Fetch(queue, id) is null && !queue.Complete(id, "late") && queue.Count == 0;
});

await Test("a late result of a running request does not reach the next one", async () =>
{
    var queue = new LispQueue();
    string slow = queue.Add("slow");
    Fetch(queue, slow);
    string error = await TimeoutText(queue, slow);
    string next = queue.Add("next");
    Fetch(queue, next);
    Task<string> wait = queue.WaitAsync(next, 2000, default);
    bool accepted = queue.Complete(slow, "late result");
    bool stillWaiting = !wait.IsCompleted;
    queue.Complete(next, "own result");
    return error.Contains("STATE UNKNOWN") && accepted && stillWaiting && await wait == "own result" && queue.Count == 0;
});

await Test("a request runs once, and unknown ids or positions give nothing", () =>
{
    var queue = new LispQueue();
    string id = queue.Add("once");
    bool skipped = queue.Part(id, 1) is null;  // a later piece cannot start a request
    bool first = Fetch(queue, id) is not null, second = Fetch(queue, id) is null;
    return Task.FromResult(skipped && first && second && queue.Part(id, -1) is null && queue.Part(id, 99) is null
        && queue.Part("unknown", 0) is null && !queue.Complete("unknown", "x"));
});

await Test("a result is accepted once, also if it arrives before the wait", async () =>
{
    var queue = new LispQueue();
    string id = queue.Add("x");
    Fetch(queue, id);
    Task<string> wait = queue.WaitAsync(id, 2000, default);
    return queue.Complete(id, "1") && !queue.Complete(id, "2") && await wait == "1";
});

await Test("starting and timing out at the same moment never disagree", async () =>
{
    for (int i = 0; i < 300; i++)
    {
        var queue = new LispQueue();
        string id = queue.Add("x");
        Task<string?> fetch = Task.Run(async () => { await Task.Delay(2); return Fetch(queue, id); });
        string error;
        try { error = await queue.WaitAsync(id, 2, default); }
        catch (TimeoutException ex) { error = ex.Message; }
        bool ran = await fetch is not null;
        if (ran != error.Contains("STATE UNKNOWN")) return false;
    }
    return true;
});

failed += Agy.AutoCadBridge.Tests.UiTests.Run(args is ["--render", var folder] ? folder : null);

Console.WriteLine(failed == 0 ? "all passed" : $"{failed} failed");
return failed == 0 ? 0 : 1;
