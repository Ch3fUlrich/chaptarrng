using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;
using NLog;
using NzbDrone.Common.Instrumentation.Extensions;
using NzbDrone.Core.Books;
using NzbDrone.Core.Datastore;
using NzbDrone.Core.DecisionEngine;
using NzbDrone.Core.Download;
using NzbDrone.Core.Messaging.Commands;
using NzbDrone.Core.Queue;

namespace NzbDrone.Core.IndexerSearch
{
    internal class BookSearchService : IExecute<BookSearchCommand>,
                               IExecute<MissingBookSearchCommand>,
                               IExecute<CutoffUnmetBookSearchCommand>
    {
        private readonly ISearchForReleases _releaseSearchService;
        private readonly IBookService _bookService;
        private readonly IBookCutoffService _bookCutoffService;
        private readonly IQueueService _queueService;
        private readonly IProcessDownloadDecisions _processDownloadDecisions;
        private readonly IScheduledMissingSearch _scheduledMissingSearch;
        private readonly Logger _logger;

        public BookSearchService(ISearchForReleases releaseSearchService,
            IBookService bookService,
            IBookCutoffService bookCutoffService,
            IQueueService queueService,
            IProcessDownloadDecisions processDownloadDecisions,
            Logger logger,
            IScheduledMissingSearch scheduledMissingSearch = null)
        {
            _scheduledMissingSearch = scheduledMissingSearch;
            _releaseSearchService = releaseSearchService;
            _bookService = bookService;
            _bookCutoffService = bookCutoffService;
            _queueService = queueService;
            _processDownloadDecisions = processDownloadDecisions;
            _logger = logger;
        }

        private static BookMediaType? ParseMediaType(string mediaType)
        {
            if (string.IsNullOrWhiteSpace(mediaType))
            {
                return null;
            }

            return mediaType.Trim().ToLowerInvariant() switch
            {
                "audiobook" => BookMediaType.Audiobook,
                "ebook" => BookMediaType.Ebook,
                _ => null
            };
        }

        private async Task<int> SearchForBooks(IEnumerable<Book> books, bool userInvokedSearch, GrabCommandRun run, HashSet<int> searchedBookIds, List<Book> authorCatalog)
        {
            var downloadedCount = 0;

            foreach (var book in books.Where(b => b?.Id > 0).OrderBy(a => a.LastSearchTime ?? DateTime.MinValue))
            {
                if (run.Stopped)
                {
                    break;
                }

                if (!searchedBookIds.Add(book.Id))
                {
                    _logger.Debug("Skipping duplicate search request for book: [{0}]", book);
                    continue;
                }

                List<DownloadDecision> decisions;

                try
                {
                    decisions = await _releaseSearchService.BookSearch(book, authorCatalog, false, userInvokedSearch, false);
                }
                catch (Exception ex)
                {
                    _logger.Error(ex, "Unable to search for book: [{0}]", book);
                    continue;
                }

                downloadedCount += await run.Process(decisions);
            }

            return downloadedCount;
        }

        internal static bool HasSearchProfile(Book book, Logger logger)
        {
            if (book == null)
            {
                return false;
            }

            if (book.Author == null || ReleaseSearchService.HasConfiguredQualityProfileForMediaType(book.Author, book.MediaType))
            {
                return true;
            }

            logger.Debug("Skipping queued {0} search for '{1}' because author '{2}' has no configured quality profile for that media type",
                book.MediaType,
                book.Title,
                book.Author.Name ?? "Unknown");
            return false;
        }

        internal static HashSet<int> GetQueuedBookIds(IEnumerable<Queue.Queue> queue)
        {
            var queuedBookIds = new HashSet<int>();

            foreach (var queueItem in queue ?? Enumerable.Empty<Queue.Queue>())
            {
                if (queueItem.Book?.Id > 0)
                {
                    queuedBookIds.Add(queueItem.Book.Id);
                    continue;
                }

                var books = queueItem.RemoteBook?.GetBooksMatchingReleaseMediaType();
                if (books == null || !books.Any())
                {
                    books = queueItem.RemoteBook?.Books;
                }

                foreach (var book in books ?? Enumerable.Empty<Book>())
                {
                    if (book?.Id > 0)
                    {
                        queuedBookIds.Add(book.Id);
                    }
                }
            }

            return queuedBookIds;
        }

        internal static HashSet<int> GetCurrentSearchTargetIds(IEnumerable<BookSearchTarget> snapshottedTargets, IEnumerable<BookSearchTarget> currentTargets, ISet<int> queuedBookIds)
        {
            var currentTargetIds = currentTargets.Select(target => target.BookId).ToHashSet();
            currentTargetIds.ExceptWith(queuedBookIds);

            return snapshottedTargets.Select(target => target.BookId)
                .Where(currentTargetIds.Contains)
                .ToHashSet();
        }

        public void Execute(BookSearchCommand message)
        {
            var bookIds = (message.BookIds ?? new List<int>())
                .Where(id => id > 0)
                .Distinct()
                .ToList();

            if (!bookIds.Any())
            {
                return;
            }

            var allowUnmonitored = message.Trigger == CommandTrigger.Manual && bookIds.Count == 1;

            var run = BeginGrabRun();
            foreach (var bookId in bookIds.TakeWhile(_ => !run.Stopped))
            {
                var userInvokedSearch = message.Trigger == CommandTrigger.Manual;
                var decisions = _releaseSearchService.BookSearch(bookId, false, userInvokedSearch, false, allowUnmonitored).GetAwaiter().GetResult();
                var grabbed = run.Process(decisions).GetAwaiter().GetResult();

                _logger.ProgressInfo("Book search completed. {0} reports downloaded.", grabbed);
            }
        }

        private GrabCommandRun BeginGrabRun() =>
            new(_processDownloadDecisions, _queueService?.GetQueue()?.Count ?? 0);

        public void Execute(MissingBookSearchCommand message)
        {
            var requestedMediaType = ParseMediaType(message.MediaType);

            // The interval-driven whole-library run is budget-gated, capped and rate-limited.
            if (message.Trigger == CommandTrigger.Scheduled && !message.AuthorId.HasValue)
            {
                (_scheduledMissingSearch ?? throw new InvalidOperationException("The scheduled missing-search policy is unavailable.")).Run(requestedMediaType);
                return;
            }

            var targets = _bookService.GetMissingBookSearchTargets(requestedMediaType, message.AuthorId);

            var totalBooks = 0;
            var totalDownloaded = 0;
            var userInvokedSearch = message.Trigger == CommandTrigger.Manual;
            var searchedBookIds = new HashSet<int>();
            var run = BeginGrabRun();

            _logger.ProgressInfo("Performing missing search...");

            foreach (var authorTargets in targets.GroupBy(target => target.AuthorId).OrderBy(group => group.Key).TakeWhile(_ => !run.Stopped))
            {
                var targetBookIds = GetCurrentSearchTargetIds(
                    authorTargets, _bookService.GetMissingBookSearchTargets(requestedMediaType, authorTargets.Key), GetQueuedBookIds(_queueService.GetQueue()));
                if (targetBookIds.Count == 0)
                {
                    continue;
                }

                var authorBooks = _bookService.GetBooksByAuthor(authorTargets.Key);
                if (authorBooks == null || authorBooks.Count == 0)
                {
                    continue;
                }

                var missing = authorBooks.Where(book => book != null && targetBookIds.Contains(book.Id)).ToList();
                missing = missing.Where(book => HasSearchProfile(book, _logger)).ToList();
                totalBooks += missing.Count;
                totalDownloaded += SearchForBooks(missing, userInvokedSearch, run, searchedBookIds, authorBooks).GetAwaiter().GetResult();
            }

            _logger.ProgressInfo("Completed search for {0} books. {1} reports downloaded.", totalBooks, totalDownloaded);
        }

        public void Execute(CutoffUnmetBookSearchCommand message)
        {
            var requestedMediaType = ParseMediaType(message.MediaType);
            var qualitiesBelowCutoff = _bookCutoffService.GetQualitiesBelowCutoff();
            var targets = _bookCutoffService.GetCutoffUnmetSearchTargets(qualitiesBelowCutoff, requestedMediaType, message.AuthorId);

            var totalBooks = 0;
            var totalDownloaded = 0;
            var userInvokedSearch = message.Trigger == CommandTrigger.Manual;
            var searchedBookIds = new HashSet<int>();
            var run = BeginGrabRun();

            _logger.ProgressInfo("Performing cutoff unmet search...");

            foreach (var authorTargets in targets.GroupBy(target => target.AuthorId).OrderBy(group => group.Key).TakeWhile(_ => !run.Stopped))
            {
                var targetBookIds = GetCurrentSearchTargetIds(
                    authorTargets, _bookCutoffService.GetCutoffUnmetSearchTargets(qualitiesBelowCutoff, requestedMediaType, authorTargets.Key), GetQueuedBookIds(_queueService.GetQueue()));

                if (targetBookIds.Count == 0)
                {
                    continue;
                }

                var authorBooks = _bookService.GetBooksByAuthor(authorTargets.Key);
                if (authorBooks == null || authorBooks.Count == 0)
                {
                    continue;
                }

                var cutoffUnmet = authorBooks.Where(book => book != null && targetBookIds.Contains(book.Id)).ToList();
                cutoffUnmet = cutoffUnmet.Where(book => HasSearchProfile(book, _logger)).ToList();
                totalBooks += cutoffUnmet.Count;
                totalDownloaded += SearchForBooks(cutoffUnmet, userInvokedSearch, run, searchedBookIds, authorBooks).GetAwaiter().GetResult();
            }

            _logger.ProgressInfo("Completed cutoff unmet search for {0} books. {1} reports downloaded.", totalBooks, totalDownloaded);
        }
    }
}
