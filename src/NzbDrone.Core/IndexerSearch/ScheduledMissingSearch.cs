using System;
using System.Collections.Generic;
using System.Linq;
using NLog;
using NzbDrone.Core.Books;
using NzbDrone.Core.Configuration;
using NzbDrone.Core.Download;
using NzbDrone.Core.Download.GrabBudget;
using NzbDrone.Core.Queue;

namespace NzbDrone.Core.IndexerSearch
{
    public class ScheduledMissingSearchResult
    {
        public bool Ran { get; set; }
        public int Planned { get; set; }
        public int Searched { get; set; }
        public int Grabbed { get; set; }
        public int WouldGrab { get; set; }
        public GrabBudgetStopReason StopReason { get; set; }
        public string Message { get; set; }
    }

    public interface IScheduledMissingSearch
    {
        ScheduledMissingSearchResult Run(BookMediaType? mediaType);
    }

    // The interval-driven whole-library missing search. Unlike a manual "search all", it only runs
    // while the grab budget is enabled, is capped per run, skips recently searched rows and rows that
    // used up their retries, and stops as soon as the budget says so.
    public class ScheduledMissingSearch : IScheduledMissingSearch
    {
        private const int MaxConsecutiveSearchErrors = 3;

        private readonly ISearchForReleases _releaseSearchService;
        private readonly IBookService _bookService;
        private readonly IQueueService _queueService;
        private readonly IProcessScheduledDownloadDecisions _processDownloadDecisions;
        private readonly IGrabBudgetService _grabBudgetService;
        private readonly IConfigService _configService;
        private readonly IMissingSearchAttemptRepository _attempts;
        private readonly Logger _logger;

        public ScheduledMissingSearch(ISearchForReleases releaseSearchService,
            IBookService bookService,
            IQueueService queueService,
            IProcessScheduledDownloadDecisions processDownloadDecisions,
            IGrabBudgetService grabBudgetService,
            IConfigService configService,
            IMissingSearchAttemptRepository attempts,
            Logger logger)
        {
            _releaseSearchService = releaseSearchService;
            _bookService = bookService;
            _queueService = queueService;
            _processDownloadDecisions = processDownloadDecisions;
            _grabBudgetService = grabBudgetService;
            _configService = configService;
            _attempts = attempts;
            _logger = logger;
        }

        public ScheduledMissingSearchResult Run(BookMediaType? mediaType)
        {
            var result = new ScheduledMissingSearchResult();
            var startedAt = DateTime.UtcNow;

            // Dry-run only has an effect while the budget is enabled, so "enabled" is the gate.
            if (!_configService.GrabBudgetEnabled)
            {
                result.Message = "Scheduled missing search skipped: the grab budget is disabled. Enable it (dry-run is fine) to allow scheduled searches.";
                _logger.Warn(result.Message);
                return result;
            }

            var initialQueue = _queueService.GetQueue();
            var initialQueueCount = initialQueue?.Count ?? 0;
            var entry = _grabBudgetService.CheckBudget(0, initialQueueCount);
            if (!entry.Allowed)
            {
                return Stop(result, entry, 0, startedAt);
            }

            result.Ran = true;
            var dryRun = _configService.GrabBudgetDryRun;
            var batchDetails = dryRun ? new GrabBudgetDetails() : null;

            var targets = _bookService.GetMissingBookSearchTargets(mediaType, null);
            var missingIds = targets.Select(target => target.BookId).ToHashSet();
            // The complete missing set includes queued books, which can return to the search
            // pool if their downloads fail. A media-scoped snapshot cannot prove a row recovered.
            if (!mediaType.HasValue)
            {
                _attempts.DeleteExcept(missingIds);
            }

            var queued = BookSearchService.GetQueuedBookIds(initialQueue);
            var attempts = _attempts.ForBooks(missingIds).ToDictionary(attempt => attempt.BookId);
            var candidates = targets.Where(target => !queued.Contains(target.BookId))
                .Select(target =>
                {
                    attempts.TryGetValue(target.BookId, out var attempt);
                    return new MissingSearchCandidate
                    {
                        BookId = target.BookId,
                        AuthorId = target.AuthorId,
                        LastSearchTime = target.LastSearchTime,
                        Attempts = attempt?.Attempts ?? 0,
                        LastAttemptAt = attempt?.LastAttemptAt
                    };
                });

            var options = new MissingSearchPlanOptions
            {
                MaxRows = _configService.MissingSearchMaxRows,
                Cooldown = TimeSpan.FromHours(Math.Clamp(_configService.MissingSearchCooldownHours, 0, (int)TimeSpan.MaxValue.TotalHours)),
                MaxAttempts = _configService.MissingSearchMaxAttempts
            };

            var plan = MissingSearchPlanner.Plan(candidates, startedAt, options);
            result.Planned = plan.Count;

            var targetsByAuthor = targets.ToLookup(target => target.AuthorId);
            var lastPlannedBookByAuthor = plan.GroupBy(item => item.AuthorId)
                .ToDictionary(group => group.Key, group => group.Last().BookId);
            var catalogs = new Dictionary<int, (HashSet<int> CurrentIds, List<Book> Books)>();
            var errors = 0;

            for (var index = 0; index < plan.Count; index++)
            {
                var item = plan[index];
                var queue = _queueService.GetQueue();
                var currentQueued = BookSearchService.GetQueuedBookIds(queue);
                var effectiveWouldGrab = _configService.GrabBudgetDryRun ? result.WouldGrab : 0;
                var queueCount = Math.Max(queue?.Count ?? 0, initialQueueCount + result.Grabbed);

                var check = _configService.GrabBudgetEnabled
                    ? _grabBudgetService.CheckBudget(result.Grabbed + effectiveWouldGrab, queueCount + effectiveWouldGrab, additionalDailyGrabs: effectiveWouldGrab)
                    : GrabBudgetResult.Block(GrabBudgetStopReason.None, "The grab budget was disabled during scheduled missing search.");

                if (!check.Allowed)
                {
                    return Stop(result, check, plan.Count - index, startedAt, batchDetails);
                }

                if (!catalogs.TryGetValue(item.AuthorId, out var catalog))
                {
                    var currentIds = BookSearchService.GetCurrentSearchTargetIds(targetsByAuthor[item.AuthorId],
                        _bookService.GetMissingBookSearchTargets(mediaType, item.AuthorId), currentQueued);
                    var authorBooks = currentIds.Count > 0 ? _bookService.GetBooksByAuthor(item.AuthorId) : null;
                    catalog = (currentIds, authorBooks);
                    catalogs.Add(item.AuthorId, catalog);
                }

                if (lastPlannedBookByAuthor[item.AuthorId] == item.BookId)
                {
                    catalogs.Remove(item.AuthorId);
                }

                if (!catalog.CurrentIds.Contains(item.BookId) || currentQueued.Contains(item.BookId))
                {
                    continue;
                }

                var book = catalog.Books?.FirstOrDefault(candidate => candidate?.Id == item.BookId);
                if (!BookSearchService.HasSearchProfile(book, _logger))
                {
                    continue;
                }

                // Reaching the plan after the reset window begins a new count.
                var restart = options.MaxAttempts > 0 && item.Attempts >= options.MaxAttempts;
                result.Searched++;

                ProcessedDecisions processed = null;
                try
                {
                    var decisions = _releaseSearchService.BookSearch(book, catalog.Books, false, false, false).GetAwaiter().GetResult();
                    processed = _processDownloadDecisions.ProcessScheduledDecisions(decisions,
                        new ScheduledGrabBudget(result.Grabbed, result.WouldGrab, initialQueueCount)).GetAwaiter().GetResult();
                    result.Grabbed += processed.Grabbed.Count;
                    result.WouldGrab += processed.WouldGrabCount;
                    if (processed.BatchDetails != null)
                    {
                        batchDetails ??= new GrabBudgetDetails();
                        batchDetails.Append(processed.BatchDetails);
                    }

                    errors = 0;
                }
                catch (Exception ex)
                {
                    _logger.Error(ex, "Scheduled missing search failed for book: [{0}]", book);
                    errors++;
                }

                if (!dryRun && !_configService.GrabBudgetDryRun)
                {
                    _attempts.RecordAttempt(item.BookId, DateTime.UtcNow, restart);
                }

                if (processed?.Budget is { Allowed: false } budget && budget.StopReason != GrabBudgetStopReason.IndexerCooldown)
                {
                    return Stop(result, budget, plan.Count - index - 1, startedAt, batchDetails);
                }

                if (errors >= MaxConsecutiveSearchErrors)
                {
                    result.Message = $"Scheduled missing search aborted after {errors} consecutive search errors.";
                    _logger.Warn(result.Message);
                    return batchDetails == null ? result : RecordBatch(result, 0, startedAt, batchDetails);
                }
            }

            result.Message = $"Scheduled missing search finished: {result.Searched} of {result.Planned} planned rows searched, {result.Grabbed} grabbed, {result.WouldGrab} would grab.";
            _logger.Info(result.Message);
            return batchDetails == null ? result : RecordBatch(result, 0, startedAt, batchDetails);
        }

        private ScheduledMissingSearchResult Stop(ScheduledMissingSearchResult result, GrabBudgetResult budget, int skipped, DateTime startedAt, GrabBudgetDetails details = null)
        {
            result.StopReason = budget.StopReason;
            result.Message = result.Ran
                ? $"Scheduled missing search stopped after {result.Searched} of {result.Planned} planned rows: {budget.Reason}"
                : $"Scheduled missing search not started: {budget.Reason}";
            _logger.Info(result.Message);
            return RecordBatch(result, skipped, startedAt, details);
        }

        private ScheduledMissingSearchResult RecordBatch(ScheduledMissingSearchResult result, int skipped, DateTime startedAt, GrabBudgetDetails details)
        {
            _grabBudgetService.RecordBatch(result.Grabbed + result.WouldGrab, skipped, 0, result.StopReason, startedAt, details?.Format(result.Message) ?? result.Message);
            return result;
        }
    }
}
