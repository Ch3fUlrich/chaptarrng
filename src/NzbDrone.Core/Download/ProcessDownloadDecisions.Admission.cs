using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;
using NzbDrone.Core.Books;
using NzbDrone.Core.Configuration;
using NzbDrone.Core.DecisionEngine;
using NzbDrone.Core.Download.GrabBudget;
using NzbDrone.Core.Download.Pending;
using NzbDrone.Core.IndexerSearch;
using NzbDrone.Core.MediaFiles;
using NzbDrone.Core.Parser.Model;
using NzbDrone.Core.Qualities;

namespace NzbDrone.Core.Download
{
    public partial class ProcessDownloadDecisions
    {
        public async Task<ProcessedDecisionResult> ProcessDecision(DownloadDecision decision, int? downloadClientId)
        {
            GrabBudgetResult = GrabBudgetResult.Allow();

            if (decision == null)
            {
                return ProcessedDecisionResult.Skipped;
            }

            if (!IsQualifiedReport(decision))
            {
                return ProcessedDecisionResult.Rejected;
            }

            // Indexer pushes are unattended and share the budget with search and RSS runs.
            var budgetEnabled = IsGrabBudgetEnabled();
            var isDryRun = budgetEnabled && _configService.GrabBudgetDryRun;
            var shelfRouting = new AudiobookShelfRoutingBatch(_shelfRouter, _logger);
            if (decision.TemporarilyRejected)
            {
                if (isDryRun)
                {
                    return ProcessedDecisionResult.Skipped;
                }

                _pendingReleaseService.Add(decision, PendingReleaseReason.Delay);

                return ProcessedDecisionResult.Pending;
            }

            if (ShouldHoldShelf(shelfRouting, decision.RemoteBook))
            {
                return ProcessedDecisionResult.Skipped;
            }

            using var bookClaim = isDryRun ? null : ClaimBooks(decision, GetLegacyBookIds(new[] { decision }));
            if (!isDryRun && bookClaim == null)
            {
                return ProcessedDecisionResult.Skipped;
            }

            var cooldown = budgetEnabled && GetCooldownIndexerIds().Contains(decision.RemoteBook.Release?.IndexerId ?? 0);
            var (budget, reservation) = cooldown
                ? (GrabBudgetResult.Block(GrabBudgetStopReason.IndexerCooldown, "The indexer is on cooldown."), null)
                : PrepareGrab(budgetEnabled, isDryRun, 0, budgetEnabled ? GetActiveQueueCount() : 0, 0);
            using var budgetReservation = reservation;
            if (budgetEnabled)
            {
                var startedAt = DateTime.UtcNow;
                if (!budget.Allowed)
                {
                    GrabBudgetResult = budget;
                    _logger.Info("Grab budget exhausted ({0}): {1} Skipping pushed release.", budget.StopReason, budget.Reason);
                }

                if (isDryRun)
                {
                    var detail = budget.Allowed ? "[would grab]" : $"[skipped: {budget.StopReason}]";
                    var detailSuffix = budget.Allowed ? shelfRouting.GrabSuffixes(decision.RemoteBook, includeDetail: true).Detail : null;
                    _grabBudgetService.RecordBatch(budget.Allowed ? 1 : 0, budget.Allowed ? 0 : 1, 0,
                        budget.StopReason, startedAt, $"{detail} {decision.RemoteBook.Release?.Title}{detailSuffix}");
                }

                if (!budget.Allowed || isDryRun)
                {
                    return ProcessedDecisionResult.Skipped;
                }
            }

            var result = await ProcessDecisionInternal(decision, shelfRouting, downloadClientId);

            if (result == ProcessedDecisionResult.Pending)
            {
                _pendingReleaseService.Add(decision, PendingReleaseReason.Delay);
            }
            else if (result == ProcessedDecisionResult.Failed)
            {
                _pendingReleaseService.Add(decision, PendingReleaseReason.DownloadClientUnavailable);
            }
            else if (result == ProcessedDecisionResult.Grabbed)
            {
                budgetReservation?.Complete();
                bookClaim.Complete();
            }

            return result;
        }

        private (GrabBudgetResult Budget, GrabBudgetReservation Reservation) PrepareGrab(
            bool enabled, bool dryRun, int runCount, int queueCount, int simulated)
        {
            if (!enabled)
            {
                return (GrabBudgetResult.Allow(), null);
            }

            return dryRun
                ? (_grabBudgetService.CheckBudget(runCount, queueCount, additionalDailyGrabs: simulated), null)
                : _grabBudgetService.ReserveGrab(runCount, queueCount);
        }

        private AutomaticGrabClaims.Claim ClaimBooks(DownloadDecision decision, IDictionary<int, int> legacyIds)
        {
            var books = decision.RemoteBook.Books;
            var queued = BookSearchService.GetQueuedBookIds(_queueService?.GetQueue());
            return books.Any(book => queued.Contains(book.Id)) ? null : _bookClaims.TryClaim(GetBookWorkIds(books, legacyIds));
        }

        private bool HasImportedMedia(RemoteBook remote)
        {
            var mediaType = QualityMediaTypeHelper.DetectMediaType(remote.ParsedBookInfo?.Quality?.Quality ?? Quality.Unknown, remote.Release);
            return _configService?.AllowReplacingAndMovingLibraryFiles != true && remote.Books.Any(book =>
                book.BookFiles?.Any(file => (QualityMediaTypeHelper.GetKnownMediaType(file.Quality?.Quality) ??
                    (file.MediaType == "ebook" ? BookMediaType.Ebook : BookMediaType.Audiobook)) == (mediaType ?? book.MediaType) &&
                    !ShelfMountSafety.IsMissingOnAvailableShelf(file, _diskProvider, _rootFolderService)) == true);
        }

        private bool ShouldHoldShelf(AudiobookShelfRoutingBatch batch, RemoteBook remote)
        {
            if (_shelfRouter == null || _configService?.AudiobookShelfRoutingMode != AudiobookShelfRoutingMode.Enforce ||
                remote.Books?.Any(book => book.MediaType == BookMediaType.Audiobook) != true ||
                QualityMediaTypeHelper.GetKnownMediaType(remote.ParsedBookInfo?.Quality?.Quality) == BookMediaType.Ebook)
            {
                return false;
            }

            var reason = batch.Try(() =>
            {
                var routing = batch.Routing;
                var shelf = routing?.DecideGrab(remote);
                return shelf?.Shelf == null
                    ? shelf?.UndecidedReason ?? "routing unavailable"
                    : routing.GetDestinationConflict(shelf) ?? string.Empty;
            });

            if (reason == string.Empty)
            {
                return false;
            }

            _logger.Info("[shelf-routing] Skipping automatic grab of '{0}': {1}.", remote.Release?.Title, reason ?? "routing unavailable");
            return true;
        }
    }
}
