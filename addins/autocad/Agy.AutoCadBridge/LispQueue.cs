using System.Collections.Concurrent;

namespace Agy.AutoCadBridge;

/// <summary>
/// AutoLISP requests that AutoCAD fetches from memory, piece by piece. No file is written or loaded, so nothing has to
/// be added to TRUSTEDPATHS.
///
/// Every request has its own id: a late result can only complete its own request, and a request that timed out before
/// AutoCAD started it can never run afterwards.
/// </summary>
internal sealed class LispQueue
{
    // AutoLISP functions exchange strings in pieces of this size; the caller joins them.
    public const int PartLength = 2000;

    private sealed class Request(List<string> parts)
    {
        public readonly List<string> Parts = parts;
        public readonly TaskCompletionSource<string> Done = new(TaskCreationOptions.RunContinuationsAsynchronously);
        public bool Started;
    }

    private readonly ConcurrentDictionary<string, Request> _requests = new();

    public int Count => _requests.Count;

    /// <summary>Split into pieces without separating the two halves of a surrogate pair.</summary>
    public static List<string> Split(string text)
    {
        var parts = new List<string>();
        for (int start = 0; start < text.Length;)
        {
            int length = Math.Min(PartLength, text.Length - start);
            if (start + length < text.Length && char.IsHighSurrogate(text[start + length - 1]))
                length--;
            parts.Add(text.Substring(start, length));
            start += length;
        }
        return parts;
    }

    /// <summary>Register an expression and return its id. One progn lets the caller read several expressions as one.</summary>
    public string Add(string expression)
    {
        string id = Guid.NewGuid().ToString("N");
        // The line break keeps the closing parenthesis out of a comment at the end of the expression.
        _requests[id] = new Request(Split("(progn " + expression + "\n)"));
        return id;
    }

    /// <summary>
    /// Piece of a request, or null after the last one. The first piece starts the request and is given out only once,
    /// so an unknown, cancelled or finished request, or a second run of the same one, gets nothing.
    /// </summary>
    public string? Part(string id, int index)
    {
        if (!_requests.TryGetValue(id, out Request? request))
            return null;
        lock (request)
        {
            if (!_requests.ContainsKey(id))  // cancelled between the lookup and the lock
                return null;
            if (index == 0)
            {
                if (request.Started)
                    return null;
                request.Started = true;
            }
            return request.Started && index >= 0 && index < request.Parts.Count ? request.Parts[index] : null;
        }
    }

    /// <summary>Complete exactly this request. Returns false if it is unknown, cancelled or already finished.</summary>
    public bool Complete(string id, string payload) =>
        _requests.TryRemove(id, out Request? request) && request.Done.TrySetResult(payload);

    /// <summary>Remove a request that could not be sent to AutoCAD.</summary>
    public void Remove(string id) => _requests.TryRemove(id, out _);

    /// <summary>Wait for the result. The error after a timeout says whether AutoCAD had started the request.</summary>
    public async Task<string> WaitAsync(string id, int timeoutMs, CancellationToken ct)
    {
        if (!_requests.TryGetValue(id, out Request? request))
            throw new InvalidOperationException("Unknown AutoLISP request.");
        try
        {
            return await request.Done.Task.WaitAsync(TimeSpan.FromMilliseconds(timeoutMs), ct).ConfigureAwait(false);
        }
        catch (Exception ex) when (ex is TimeoutException or OperationCanceledException)
        {
            lock (request)
            {
                if (request.Done.Task.IsCompletedSuccessfully)  // finished at the last moment
                    return request.Done.Task.Result;
                if (!request.Started)
                {
                    _requests.TryRemove(id, out _);
                    throw new TimeoutException(
                        "AutoCAD did not start the command in time (a dialog or another command may be open). "
                        + "The command was cancelled and will not run later.");
                }
            }
            // Keep it: its late result must be accepted here and not reach another request.
            throw new TimeoutException(
                "AutoCAD started the command but has not finished it (a dialog may be open). "
                + "[STATE UNKNOWN: do not save this drawing, check it first]");
        }
    }
}
