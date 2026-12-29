using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;
using NLog;
using NzbDrone.Common.Disk;
using NzbDrone.Core.RootFolders;
using NzbDrone.Common.Instrumentation;
using NzbDrone.Core.Books;
using NzbDrone.Core.Configuration;
using NzbDrone.Core.DecisionEngine;
using NzbDrone.Core.Download.Clients;
using NzbDrone.Core.Download.GrabBudget;
using NzbDrone.Core.Download.Pending;
using NzbDrone.Core.Exceptions;
using NzbDrone.Core.Indexers;
using NzbDrone.Core.Queue;

namespace NzbDrone.Core.Download
{
    public interface IProcessDownloadDecisions
    {
        Task<ProcessedDecisions> ProcessDecisions(List<DownloadDecision> decisions);
        Task<ProcessedDecisions> ProcessCommandDecisions(List<DownloadDecision> decisions, ScheduledGrabBudget run);
        Task<ProcessedDecisionResult> ProcessDecision(DownloadDecision decision, int? downloadClientId);
    }

    public sealed record ScheduledGrabBudget(int Grabbed, int WouldGrab, int InitialQueueCount);

    public interface IProcessScheduledDownloadDecisions
    {
        Task<ProcessedDecisions> ProcessScheduledDecisions(List<DownloadDecision> decisions, ScheduledGrabBudget run);
    }

    public partial class ProcessDownloadDecisions : IProcessDownloadDecisions, IProcessScheduledDownloadDecisions
    {
        private readonly IDownloadService _downloadService;
        private readonly IPrioritizeDownloadDecision _prioritizeDownloadDecision;
        private readonly IPendingReleaseService _pendingReleaseService;
        private readonly IConfigService _configService;
        private readonly IBookshelfLegacyIdentityMapService _legacyIdentityMapService;
        private readonly Logger _logger;
        private readonly IGrabBudgetService _grabBudgetService;
        private readonly IQueueService _queueService;
        private readonly IIndexerStatusService _indexerStatusService;
        private readonly IAudiobookShelfRouter _shelfRouter;
        private readonly IDiskProvider _diskProvider;
        private readonly IRootFolderService _rootFolderService;
        private readonly AutomaticGrabClaims _bookClaims = new();

        // Result of the most recently completed call; diagnostic only. Decisions inside a call use a local copy.
        public GrabBudgetResult GrabBudgetResult { get; private set; } = GrabBudgetResult.Allow();

        public ProcessDownloadDecisions(IDownloadService downloadService,
                                        IPrioritizeDownloadDecision prioritizeDownloadDecision,
                                        IPendingReleaseService pendingReleaseService,
                                        IConfigService configService,
                                        IBookshelfLegacyIdentityMapService legacyIdentityMapService,
                                        Logger logger,
                                        IGrabBudgetService grabBudgetService = null,
                                        IQueueService queueService = null,
                                        IIndexerStatusService indexerStatusService = null,
                                        IAudiobookShelfRouter shelfRouter = null,
                                        IDiskProvider diskProvider = null,
                                        IRootFolderService rootFolderService = null)
        {
            _downloadService = downloadService;
            _prioritizeDownloadDecision = prioritizeDownloadDecision;
            _pendingReleaseService = pendingReleaseService;
            _configService = configService;
            _legacyIdentityMapService = legacyIdentityMapService;
            _logger = logger;
            _grabBudgetService = grabBudgetService;
            _queueService = queueService;
            _indexerStatusService = indexerStatusService;
            _shelfRouter = shelfRouter;
            _diskProvider = diskProvider;
            _rootFolderService = rootFolderService;
        }

        public Task<ProcessedDecisions> ProcessDecisions(List<DownloadDecision> decisions)
        {
            return ProcessDecisions(decisions, null);
        }

        public Task<ProcessedDecisions> ProcessCommandDecisions(List<DownloadDecision> decisions, ScheduledGrabBudget run)
        {
            return ProcessDecisions(decisions, run);
        }

        public Task<ProcessedDecisions> ProcessScheduledDecisions(List<DownloadDecision> decisions, ScheduledGrabBudget run)
        {
            ArgumentNullException.ThrowIfNull(run);
            return ProcessDecisions(decisions, run, scheduled: true);
        }

        private async Task<ProcessedDecisions> ProcessDecisions(List<DownloadDecision> decisions, ScheduledGrabBudget run, bool scheduled = false)
        {
            // Run-local: this class is a singleton and RSS sync and search commands call it concurrently.
            var budgetResult = GrabBudgetResult.Allow();
            var runStartedAt = DateTime.UtcNow;

            var qualifiedReports = GetQualifiedReports(decisions);
            var prioritizedDecisions = _prioritizeDownloadDecision.PrioritizeDecisions(qualifiedReports);
            var legacyBookIds = GetLegacyBookIds(decisions);
            var grabbed = new List<DownloadDecision>();
            var pending = new List<DownloadDecision>();
            var rejected = decisions.Where(d => d.Rejected).ToList();

            var pendingAddQueue = new List<Tuple<DownloadDecision, PendingReleaseReason>>();

            var usenetFailed = false;
            var torrentFailed = false;

            var budgetEnabled = IsGrabBudgetEnabled();
            var queueSnapshot = budgetEnabled ? GetActiveQueueCount() : 0;
            if (run != null)
            {
                queueSnapshot = Math.Max(queueSnapshot, run.InitialQueueCount + run.Grabbed);
            }
            var maxConsecutiveFailures = budgetEnabled ? _configService.GrabBudgetMaxConsecutiveFailures : 0;
            var consecutiveFailures = 0;
            var skippedCount = 0;
            var failedCount = 0;
            var indexerCooldownSkipped = false;
            var cooldownIndexerIds = budgetEnabled ? GetCooldownIndexerIds() : new HashSet<int>();

            var isDryRun = budgetEnabled && (_configService?.GrabBudgetDryRun ?? false);
            var wouldGrabCount = 0;
            var wouldGrabbed = isDryRun ? new List<DownloadDecision>() : null;
            var batchDetails = isDryRun ? new GrabBudgetDetails() : null;
            var shelfRouting = new AudiobookShelfRoutingBatch(_shelfRouter, _logger);

            for (var index = 0; index < prioritizedDecisions.Count; index++)
            {
                if (scheduled && (!budgetEnabled || !IsGrabBudgetEnabled()))
                {
                    budgetResult = GrabBudgetResult.Block(GrabBudgetStopReason.None, "The grab budget was disabled during scheduled missing search.");
                    break;
                }

                var report = prioritizedDecisions[index];
                var downloadProtocol = report.RemoteBook.Release.DownloadProtocol;

                //Skip if already grabbed
                if (IsBookProcessed(isDryRun ? wouldGrabbed : grabbed, report, legacyBookIds))
                {
                    continue;
                }

                if (report.TemporarilyRejected)
                {
                    if (!isDryRun)
                    {
                        PreparePending(pendingAddQueue, grabbed, pending, report, PendingReleaseReason.Delay, legacyBookIds);
                    }
                    continue;
                }

                if ((downloadProtocol == DownloadProtocol.Usenet && usenetFailed) ||
                    (downloadProtocol == DownloadProtocol.Torrent && torrentFailed))
                {
                    if (!isDryRun)
                    {
                        PreparePending(pendingAddQueue, grabbed, pending, report, PendingReleaseReason.DownloadClientUnavailable, legacyBookIds);
                    }
                    continue;
                }

                if (ShouldHoldShelf(shelfRouting, report.RemoteBook))
                {
                    skippedCount++;
                    batchDetails?.Add($"[skipped: undecided shelf] {report.RemoteBook.Release.Title}");
                    continue;
                }

                if (cooldownIndexerIds.Contains(report.RemoteBook?.Release?.IndexerId ?? 0))
                {
                    skippedCount++;
                    indexerCooldownSkipped = true;
                    _logger.Debug("Skipping grab from Indexer {0} due to indexer cooldown.", report.RemoteBook?.Release?.IndexerId);

                    batchDetails?.Add($"[skipped: {GrabBudgetStopReason.IndexerCooldown}] {report.RemoteBook?.Release?.Title}");

                    continue;
                }

                using var bookClaim = isDryRun ? null : ClaimBooks(report, legacyBookIds);
                if (!isDryRun && bookClaim == null)
                {
                    continue;
                }

                var simulatedGrabs = isDryRun ? wouldGrabCount + (run?.WouldGrab ?? 0) : 0;
                var (budget, reservation) = PrepareGrab(budgetEnabled, isDryRun,
                    (run?.Grabbed ?? 0) + grabbed.Count + simulatedGrabs, queueSnapshot + grabbed.Count + simulatedGrabs, simulatedGrabs);
                using var budgetReservation = reservation;
                if (budgetEnabled)
                {

                    if (!budget.Allowed)
                    {
                        if (budgetResult.StopReason == GrabBudgetStopReason.None)
                        {
                            budgetResult = budget;
                        }

                        if (isDryRun)
                        {
                            skippedCount++;
                            batchDetails.Add($"[skipped: {budget.StopReason}] {report.RemoteBook?.Release?.Title}");
                            continue;
                        }
                        else
                        {
                            _logger.Info("Grab budget exhausted ({0}): {1} Leaving {2} of {3} prioritized decision(s) un-grabbed.",
                                budget.StopReason,
                                budget.Reason,
                                prioritizedDecisions.Count - index,
                                prioritizedDecisions.Count);
                            skippedCount += prioritizedDecisions.Count - index;
                            break;
                        }
                    }


                }

                if (isDryRun)
                {
                    wouldGrabCount++;
                    wouldGrabbed.Add(report);

                    var authorId = report.RemoteBook?.Author?.Id ?? 0;
                    var bookIds = string.Join(",", report.RemoteBook?.Books?.Select(b => b.Id) ?? Enumerable.Empty<int>());
                    var runLimit = _configService?.GrabBudgetMaxPerRun ?? 0;
                    var totalWouldGrab = wouldGrabCount + (run?.WouldGrab ?? 0);

                    var (logSuffix, detailSuffix) = shelfRouting.GrabSuffixes(report.RemoteBook, includeDetail: batchDetails.HasSpace);
                    _logger.Info("[dry-run] would grab '{0}' (author {1}/book {2}, {3} of {4}){5}",
                        report.RemoteBook?.Release?.Title,
                        authorId,
                        bookIds,
                        totalWouldGrab,
                        runLimit,
                        logSuffix ?? "");

                    batchDetails.Add($"[would grab] {report.RemoteBook?.Release?.Title}{detailSuffix}");

                    continue;
                }

                var result = await ProcessDecisionInternal(report, shelfRouting);
                var stopRun = false;

                switch (result)
                {
                    case ProcessedDecisionResult.Grabbed:
                        {
                            grabbed.Add(report);
                            consecutiveFailures = 0;

                            budgetReservation?.Complete();
                            bookClaim.Complete();
                            break;
                        }

                    case ProcessedDecisionResult.Pending:
                        {
                            PreparePending(pendingAddQueue, grabbed, pending, report, PendingReleaseReason.Delay, legacyBookIds);
                            break;
                        }

                    case ProcessedDecisionResult.Rejected:
                        {
                            rejected.Add(report);
                            break;
                        }

                    case ProcessedDecisionResult.Failed:
                        {
                            failedCount++;
                            consecutiveFailures++;
                            PreparePending(pendingAddQueue, grabbed, pending, report, PendingReleaseReason.DownloadClientUnavailable, legacyBookIds);

                            if (downloadProtocol == DownloadProtocol.Usenet)
                            {
                                usenetFailed = true;
                            }
                            else if (downloadProtocol == DownloadProtocol.Torrent)
                            {
                                torrentFailed = true;
                            }

                            if (budgetEnabled && maxConsecutiveFailures > 0 && consecutiveFailures >= maxConsecutiveFailures)
                            {
                                budgetResult = GrabBudgetResult.Block(
                                    GrabBudgetStopReason.ConsecutiveFailures,
                                    $"Grab budget stopped: {consecutiveFailures} consecutive grab failure(s).");
                                _logger.Warn("Grab budget stopped ({0}): {1} Leaving {2} of {3} prioritized decision(s) un-grabbed.",
                                    budgetResult.StopReason,
                                    budgetResult.Reason,
                                    prioritizedDecisions.Count - index - 1,
                                    prioritizedDecisions.Count);
                                stopRun = true;
                            }

                            break;
                        }

                    case ProcessedDecisionResult.Skipped:
                        {
                            skippedCount++;
                            break;
                        }
                }

                if (stopRun)
                {
                    skippedCount += prioritizedDecisions.Count - 1 - index;
                    break;
                }
            }

            if (budgetEnabled && indexerCooldownSkipped && budgetResult.StopReason == GrabBudgetStopReason.None)
            {
                budgetResult = GrabBudgetResult.Block(
                    GrabBudgetStopReason.IndexerCooldown,
                    "One or more releases were skipped due to indexer cooldown.");
            }

            if (pendingAddQueue.Any())
            {
                _pendingReleaseService.AddMany(pendingAddQueue);
            }

            // ScheduledMissingSearch records the summary for the whole run.
            if (!scheduled && budgetEnabled && decisions != null && decisions.Any())
            {
                _grabBudgetService.RecordBatch(isDryRun ? wouldGrabCount : grabbed.Count, skippedCount, failedCount, budgetResult.StopReason, runStartedAt,
                    batchDetails?.Format());
            }

            GrabBudgetResult = budgetResult;

            return new ProcessedDecisions(grabbed, pending, rejected)
            {
                WouldGrabCount = wouldGrabCount,
                Budget = budgetResult,
                BatchDetails = scheduled ? batchDetails : null
            };
        }

        internal List<DownloadDecision> GetQualifiedReports(IEnumerable<DownloadDecision> decisions)
        {
            return decisions.Where(IsQualifiedReport).ToList();
        }

        internal bool IsQualifiedReport(DownloadDecision decision)
        {
            // Process both approved and temporarily rejected
            return (decision.Approved || decision.TemporarilyRejected) && decision.RemoteBook.Books.Any() && !HasImportedMedia(decision.RemoteBook);
        }

        private bool IsGrabBudgetEnabled()
        {
            return _configService != null &&
                   _grabBudgetService != null &&
                   _configService.GrabBudgetEnabled;
        }

        private HashSet<int> GetCooldownIndexerIds()
        {
            if (_indexerStatusService == null)
            {
                return new HashSet<int>();
            }

            try
            {
                // GetBlockedProviders only returns providers that are currently disabled (backed off).
                return (_indexerStatusService.GetBlockedProviders() ?? new List<IndexerStatus>())
                    .Select(p => p.ProviderId)
                    .ToHashSet();
            }
            catch (Exception ex)
            {
                _logger.Debug(ex, "Unable to check indexer status for grab budget.");
                return new HashSet<int>();
            }
        }

        private int GetActiveQueueCount()
        {
            try
            {
                return _queueService?.GetQueue()?.Count ?? 0;
            }
            catch (Exception ex)
            {
                _logger.Debug(ex, "Unable to read active queue for grab budget; ignoring queue ceiling.");
                return 0;
            }
        }

        private IDictionary<int, int> GetLegacyBookIds(IEnumerable<DownloadDecision> decisions)
        {
            if (_configService?.BookshelfMatchCompatibility != true || _legacyIdentityMapService == null)
            {
                return new Dictionary<int, int>();
            }

            var targetIds = decisions
                .Where(decision => decision?.RemoteBook != null)
                .SelectMany(decision => decision.RemoteBook.Books ?? new List<Book>())
                .Select(book => book.Id)
                .Distinct()
                .ToList();

            return _legacyIdentityMapService.GetMappingsByTargetIds("Book", targetIds)
                .GroupBy(mapping => mapping.TargetId)
                .ToDictionary(group => group.Key, group => group.First().SourceId);
        }

        private bool IsBookProcessed(List<DownloadDecision> decisions, DownloadDecision report, IDictionary<int, int> legacyBookIds)
        {
            var bookIds = GetBookWorkIds(report.RemoteBook.Books, legacyBookIds);

            return decisions.SelectMany(r => r.RemoteBook.Books)
                            .SelectMany(book => GetBookWorkIds(new[] { book }, legacyBookIds))
                            .Intersect(bookIds)
                            .Any();
        }

        private static List<Tuple<bool, int>> GetBookWorkIds(IEnumerable<Book> books, IDictionary<int, int> legacyBookIds)
        {
            return books.Select(book => legacyBookIds.TryGetValue(book.Id, out var sourceId)
                    ? Tuple.Create(true, sourceId)
                    : Tuple.Create(false, book.Id))
                .Distinct()
                .ToList();
        }

        private void PreparePending(List<Tuple<DownloadDecision, PendingReleaseReason>> queue, List<DownloadDecision> grabbed, List<DownloadDecision> pending, DownloadDecision report, PendingReleaseReason reason, IDictionary<int, int> legacyBookIds)
        {
            // If a release was already grabbed with matching books we should store it as a fallback
            // and filter it out the next time it is processed.
            // If a higher quality release failed to add to the download client, but a lower quality release
            // was sent to another client we still list it normally so it apparent that it'll grab next time.
            // Delayed is treated the same, but only the first is listed the subsequent items as stored as Fallback.
            if (IsBookProcessed(grabbed, report, legacyBookIds) ||
                IsBookProcessed(pending, report, legacyBookIds))
            {
                reason = PendingReleaseReason.Fallback;
            }

            queue.Add(Tuple.Create(report, reason));
            pending.Add(report);
        }

        private async Task<ProcessedDecisionResult> ProcessDecisionInternal(DownloadDecision decision, AudiobookShelfRoutingBatch shelfRouting, int? downloadClientId = null)
        {
            var remoteBook = decision.RemoteBook;

            try
            {
                var suffix = shelfRouting.GrabSuffixes(remoteBook).Log;
                if (suffix == null)
                {
                    _logger.TraceSafe("Grabbing from Indexer {0} at priority {1}.", remoteBook.Release.Indexer, remoteBook.Release.IndexerPriority);
                }
                else
                {
                    shelfRouting.Try(() =>
                        _logger.Info("Grabbing from Indexer {0} at priority {1}. '{2}'{3}", CleanseLogMessage.Cleanse(remoteBook.Release.Indexer),
                            remoteBook.Release.IndexerPriority, CleanseLogMessage.Cleanse(remoteBook.Release.Title), suffix));
                }

                await _downloadService.DownloadReport(remoteBook, downloadClientId);

                return ProcessedDecisionResult.Grabbed;
            }
            catch (ExistingTorrentFoundException ex)
            {
                _logger.DebugSafe(ex, "Skipping release because it is already in a download client. " + remoteBook);
                return ProcessedDecisionResult.Skipped;
            }
            catch (MamUnsatisfiedSlotsUnavailableException ex)
            {
                _logger.DebugSafe(ex, "MAM has no safely available unsatisfied-torrent slot; storing release until later. " + remoteBook);

                return ProcessedDecisionResult.Pending;
            }
            catch (ReleaseUnavailableException)
            {
                _logger.WarnSafe("Failed to download release from indexer, no longer available. " + remoteBook);
                return ProcessedDecisionResult.Rejected;
            }
            catch (Exception ex)
            {
                if (ex is DownloadClientUnavailableException || ex is DownloadClientAuthenticationException)
                {
                    _logger.DebugSafe(ex,
                        "Failed to send release to download client, storing until later. " + remoteBook);

                    return ProcessedDecisionResult.Failed;
                }
                else
                {
                    _logger.WarnSafe(ex, "Couldn't add report to download queue. " + remoteBook);
                    return ProcessedDecisionResult.Skipped;
                }
            }
        }
    }
}
