using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;
using Moq;
using NLog;
using NUnit.Framework;
using NzbDrone.Core.Books;
using NzbDrone.Core.Configuration;
using NzbDrone.Core.DecisionEngine;
using NzbDrone.Core.Download;
using NzbDrone.Core.Download.GrabBudget;
using NzbDrone.Core.Indexers;
using NzbDrone.Core.IndexerSearch;
using NzbDrone.Core.Messaging.Commands;
using NzbDrone.Core.Parser.Model;
using NzbDrone.Core.Queue;
using NzbDrone.Core.RootFolders;
using QueueItem = NzbDrone.Core.Queue.Queue;

namespace Chaptarr.Core.Test.IndexerSearch
{
    [TestFixture]
    public partial class ScheduledMissingSearchFixture
    {
        private Mock<ISearchForReleases> _search;
        private Mock<IBookService> _books;
        private Mock<IQueueService> _queue;
        private Mock<IProcessScheduledDownloadDecisions> _process;
        private Mock<IGrabBudgetService> _budget;
        private Mock<IConfigService> _config;
        private Mock<IMissingSearchAttemptRepository> _attempts;
        private List<Book> _library;
        private List<int> _searched;
        private ScheduledMissingSearch _subject;

        private static Author Author(int id) => new() { Id = id, AudiobookQualityProfileId = 1, EbookQualityProfileId = 1 };

        [SetUp]
        public void Setup()
        {
            _search = new Mock<ISearchForReleases>();
            _books = new Mock<IBookService>();
            _queue = new Mock<IQueueService>();
            _process = new Mock<IProcessScheduledDownloadDecisions>();
            _budget = new Mock<IGrabBudgetService>();
            _config = new Mock<IConfigService>();
            _attempts = new Mock<IMissingSearchAttemptRepository>();
            _searched = new List<int>();

            // Three authors; author 10 holds a base row and a German variant row.
            _library = new List<Book>
            {
                new() { Id = 1, AuthorId = 10, Author = Author(10), MediaType = BookMediaType.Audiobook },
                new() { Id = 2, AuthorId = 10, Author = Author(10), MediaType = BookMediaType.Audiobook },
                new() { Id = 3, AuthorId = 20, Author = Author(20), MediaType = BookMediaType.Ebook },
                new() { Id = 4, AuthorId = 30, Author = Author(30), MediaType = BookMediaType.Ebook }
            };

            _books.Setup(b => b.GetMissingBookSearchTargets(It.IsAny<BookMediaType?>(), It.IsAny<int?>()))
                .Returns((BookMediaType? media, int? author) => _library
                    .Where(b => (!media.HasValue || media == b.MediaType) && (!author.HasValue || author == b.AuthorId))
                    .Select(b => new BookSearchTarget { BookId = b.Id, AuthorId = b.AuthorId, LastSearchTime = b.LastSearchTime })
                    .ToList());
            _books.Setup(b => b.GetBooksByAuthor(It.IsAny<int>()))
                .Returns((int author) => _library.Where(b => b.AuthorId == author).ToList());
            _queue.Setup(q => q.GetQueue()).Returns(new List<QueueItem>());
            _attempts.Setup(a => a.ForBooks(It.IsAny<IEnumerable<int>>())).Returns(new List<MissingSearchAttempt>());

            _search.Setup(s => s.BookSearch(It.IsAny<Book>(), It.IsAny<List<Book>>(), false, It.IsAny<bool>(), false, false))
                .Callback((Book b, List<Book> c, bool m, bool u, bool i, bool a) => _searched.Add(b.Id))
                .Returns(Task.FromResult(new List<DownloadDecision>()));
            _process.Setup(p => p.ProcessScheduledDecisions(It.IsAny<List<DownloadDecision>>(), It.IsAny<ScheduledGrabBudget>()))
                .Returns(Task.FromResult(new ProcessedDecisions(new List<DownloadDecision> { new DownloadDecision(null) }, new List<DownloadDecision>(), new List<DownloadDecision>())));

            _config.SetupGet(c => c.GrabBudgetEnabled).Returns(true);
            _config.SetupGet(c => c.MissingSearchMaxRows).Returns(10);
            _config.SetupGet(c => c.MissingSearchCooldownHours).Returns(24);
            _config.SetupGet(c => c.MissingSearchMaxAttempts).Returns(5);
            _budget.Setup(b => b.CheckBudget(It.IsAny<int>(), It.IsAny<int>(), null, It.IsAny<int>())).Returns(GrabBudgetResult.Allow());
            _budget.Setup(b => b.ReserveGrab(It.IsAny<int>(), It.IsAny<int>(), false)).Returns((GrabBudgetResult.Allow(), null));

            _subject = new ScheduledMissingSearch(_search.Object, _books.Object, _queue.Object, _process.Object,
                _budget.Object, _config.Object, _attempts.Object, LogManager.GetLogger("ScheduledMissingSearchFixture"));
        }

        [Test]
        public void does_not_run_while_the_grab_budget_is_disabled()
        {
            _config.SetupGet(c => c.GrabBudgetEnabled).Returns(false);

            var result = _subject.Run(null);

            Assert.That(result.Ran, Is.False);
            Assert.That(_searched, Is.Empty);
            _books.Verify(b => b.GetMissingBookSearchTargets(It.IsAny<BookMediaType?>(), It.IsAny<int?>()), Times.Never);
        }

        [Test]
        public void searches_every_planned_row_round_robin_and_records_attempts()
        {
            var result = _subject.Run(null);

            Assert.That(result.Ran, Is.True);
            Assert.That(_searched, Is.EqualTo(new[] { 1, 3, 4, 2 }));
            _attempts.Verify(a => a.RecordAttempt(It.IsAny<int>(), It.IsAny<DateTime>(), false), Times.Exactly(4));
        }

        [Test]
        public void stops_early_and_logs_a_batch_when_the_per_run_budget_is_used_up()
        {
            // every search grabs one; the run limit is 2
            _budget.Setup(b => b.CheckBudget(It.IsAny<int>(), It.IsAny<int>(), null))
                .Returns((int grabbed, int queue, DateTime? now, int extraDaily) => grabbed >= 2
                    ? GrabBudgetResult.Block(GrabBudgetStopReason.MaxPerRunReached, "limit")
                    : GrabBudgetResult.Allow());

            var result = _subject.Run(null);

            Assert.That(_searched, Is.EqualTo(new[] { 1, 3 }));
            Assert.That(result.Grabbed, Is.EqualTo(2));
            Assert.That(result.StopReason, Is.EqualTo(GrabBudgetStopReason.MaxPerRunReached));
            _budget.Verify(b => b.RecordBatch(2, 2, 0, GrabBudgetStopReason.MaxPerRunReached, It.IsAny<DateTime?>(), It.IsAny<string>()), Times.Once);
        }

        [TestCase(false)]
        [TestCase(true)]
        public void records_only_the_run_batch_when_processing_a_book_stops_the_run(bool dryRun)
        {
            _config.SetupGet(c => c.GrabBudgetDryRun).Returns(dryRun);
            var prior = new Mock<IPrioritizeDownloadDecision>();
            prior.Setup(p => p.PrioritizeDecisions(It.IsAny<List<DownloadDecision>>()))
                .Returns((List<DownloadDecision> decisions) => decisions);
            var downloads = new Mock<IDownloadService>();
            downloads.Setup(d => d.DownloadReport(It.IsAny<RemoteBook>(), null)).Returns(Task.CompletedTask);
            _search.Setup(s => s.BookSearch(It.IsAny<Book>(), It.IsAny<List<Book>>(), false, false, false, false))
                .Callback((Book book, List<Book> _, bool _1, bool _2, bool _3, bool _4) => _searched.Add(book.Id))
                .ReturnsAsync((Book book, List<Book> _, bool _1, bool _2, bool _3, bool _4) => new List<DownloadDecision>
                {
                    new(new RemoteBook { Books = new List<Book> { book }, Release = new ReleaseInfo { Title = "Fixture release" } })
                });

            var additionalDailyGrabs = dryRun ? 1 : 0;
            if (dryRun)
            {
                _budget.SetupSequence(b => b.CheckBudget(1, 1, null, additionalDailyGrabs))
                    .Returns(GrabBudgetResult.Allow())
                    .Returns(GrabBudgetResult.Block(GrabBudgetStopReason.MaxPerRunReached, "limit"));
            }
            else
            {
                _budget.Setup(b => b.ReserveGrab(0, 0, false)).Returns((GrabBudgetResult.Allow(), null));
                _budget.Setup(b => b.ReserveGrab(1, 1, false))
                    .Returns((GrabBudgetResult.Block(GrabBudgetStopReason.MaxPerRunReached, "limit"), null));
                _budget.SetupSequence(b => b.CheckBudget(1, 1, null, 0))
                    .Returns(GrabBudgetResult.Allow());
            }

            var logger = LogManager.GetCurrentClassLogger();
            var process = new ProcessDownloadDecisions(downloads.Object, prior.Object, null,
                _config.Object, null, logger, _budget.Object, _queue.Object);
            var subject = new ScheduledMissingSearch(_search.Object, _books.Object, _queue.Object, process,
                _budget.Object, _config.Object, _attempts.Object, logger);

            var result = subject.Run(null);

            Assert.Multiple(() =>
            {
                Assert.That(_searched, Is.EqualTo(new[] { 1, 3 }));
                Assert.That(result.Grabbed, Is.EqualTo(dryRun ? 0 : 1));
                Assert.That(result.WouldGrab, Is.EqualTo(dryRun ? 1 : 0));
                Assert.That(result.StopReason, Is.EqualTo(GrabBudgetStopReason.MaxPerRunReached));
            });
            var details = dryRun ? result.Message + "\n[would grab] Fixture release\n[skipped: MaxPerRunReached] Fixture release" : result.Message;
            _budget.Verify(b => b.RecordBatch(1, 2, 0, GrabBudgetStopReason.MaxPerRunReached, It.IsAny<DateTime?>(), details), Times.Once);
            _budget.Verify(b => b.RecordBatch(It.IsAny<int>(), It.IsAny<int>(), It.IsAny<int>(), It.IsAny<GrabBudgetStopReason>(),
                It.IsAny<DateTime?>(), It.IsAny<string>()), Times.Once);
        }

        [TestCase(0, true)]
        [TestCase(2, true)]
        [TestCase(1002, true)]
        [TestCase(2, false)]
        public void completed_search_records_one_batch_with_shelf_details_only_in_dry_run(int rows, bool dryRun)
        {
            _library = Enumerable.Range(1, rows).Select(id => new Book
            {
                Id = id, AuthorId = 10, Author = new Author { Id = 10, AudiobookQualityProfileId = 1, AudiobookRootFolderPath = System.IO.Path.GetFullPath("Audio Shelf") }, MediaType = BookMediaType.Audiobook, LanguageCode = "en"
            }).ToList();
            _config.SetupGet(c => c.GrabBudgetDryRun).Returns(dryRun);
            _config.SetupGet(c => c.MissingSearchMaxRows).Returns(rows);
            _search.Setup(s => s.BookSearch(It.IsAny<Book>(), It.IsAny<List<Book>>(), false, false, false, false))
                .ReturnsAsync((Book book, List<Book> _, bool _1, bool _2, bool _3, bool _4) => new List<DownloadDecision>
                {
                    new(new RemoteBook
                    {
                        Author = book.Author, Books = new List<Book> { book },
                        Release = new ReleaseInfo { Title = $"Release {book.Id}", DownloadProtocol = DownloadProtocol.Torrent, Indexer = "Audio Find" }
                    })
                });
            var prior = new Mock<IPrioritizeDownloadDecision>();
            prior.Setup(p => p.PrioritizeDecisions(It.IsAny<List<DownloadDecision>>()))
                .Returns((List<DownloadDecision> decisions) => decisions);
            var path = System.IO.Path.GetFullPath("Audio Shelf");
            var router = new Mock<IAudiobookShelfRouter>();
            router.Setup(r => r.GetRouting()).Returns(new AudiobookShelfRouting(new[] { new RootFolder { Id = 1, Path = path } },
                null, null, null, null));
            var downloads = new Mock<IDownloadService>();
            var logger = LogManager.GetCurrentClassLogger();
            var process = new ProcessDownloadDecisions(downloads.Object, prior.Object, null,
                _config.Object, null, logger, _budget.Object, _queue.Object, shelfRouter: router.Object);
            var subject = new ScheduledMissingSearch(_search.Object, _books.Object, _queue.Object, process,
                _budget.Object, _config.Object, _attempts.Object, logger);

            var result = subject.Run(null);

            Assert.That(result.Grabbed, Is.EqualTo(dryRun ? 0 : rows));
            Assert.That(result.WouldGrab, Is.EqualTo(dryRun ? rows : 0));
            downloads.Verify(d => d.DownloadReport(It.IsAny<RemoteBook>(), null), Times.Exactly(dryRun ? 0 : rows));
            if (dryRun)
            {
                var shelf = System.Text.Json.JsonSerializer.Serialize(path);
                var lines = Enumerable.Range(1, rows).Take(1000).Select(id =>
                    $"[would grab] Release {id} lang=en audience=adult src=metadata protocol=torrent indexer=Audio%20Find author=10 book={id} shelf={shelf}");
                var details = string.Join("\n", lines.Prepend(result.Message).Concat(rows > 1000
                    ? new[] { $"[truncated] {rows - 1000} line(s) omitted" } : Array.Empty<string>()));
                _budget.Verify(b => b.RecordBatch(rows, 0, 0, GrabBudgetStopReason.None, It.IsAny<DateTime?>(), details), Times.Once);
            }

            _budget.Verify(b => b.RecordBatch(It.IsAny<int>(), It.IsAny<int>(), It.IsAny<int>(), It.IsAny<GrabBudgetStopReason>(),
                It.IsAny<DateTime?>(), It.IsAny<string>()), Times.Exactly(dryRun ? 1 : 0));
        }

        [Test]
        public void dry_run_searches_without_consuming_retry_attempts()
        {
            _config.SetupGet(c => c.GrabBudgetDryRun).Returns(true);

            var result = _subject.Run(null);

            Assert.That(result.Searched, Is.EqualTo(4));
            _attempts.Verify(a => a.RecordAttempt(It.IsAny<int>(), It.IsAny<DateTime>(), It.IsAny<bool>()), Times.Never);
        }

        [Test]
        public void dry_run_counts_would_grabs_across_book_searches()
        {
            _config.SetupGet(c => c.GrabBudgetDryRun).Returns(true);
            _process.Setup(p => p.ProcessScheduledDecisions(It.IsAny<List<DownloadDecision>>(), It.IsAny<ScheduledGrabBudget>()))
                .ReturnsAsync(new ProcessedDecisions(new(), new(), new()) { WouldGrabCount = 1 });
            _budget.Setup(b => b.CheckBudget(2, 2, null, 2))
                .Returns(GrabBudgetResult.Block(GrabBudgetStopReason.MaxPerRunReached, "limit"));

            var result = _subject.Run(null);

            Assert.Multiple(() =>
            {
                Assert.That(_searched, Is.EqualTo(new[] { 1, 3 }));
                Assert.That(result.Grabbed, Is.Zero);
                Assert.That(result.WouldGrab, Is.EqualTo(2));
                Assert.That(result.StopReason, Is.EqualTo(GrabBudgetStopReason.MaxPerRunReached));
            });
            _process.Verify(p => p.ProcessScheduledDecisions(It.IsAny<List<DownloadDecision>>(), new ScheduledGrabBudget(0, 1, 0)), Times.Once);
        }

        [Test]
        public void scheduled_search_uses_projected_last_search_time_for_cooldown()
        {
            _library[0].LastSearchTime = DateTime.UtcNow.AddHours(-1);

            _subject.Run(null);

            Assert.That(_searched, Is.EquivalentTo(new[] { 2, 3, 4 }));
            _attempts.Verify(a => a.RecordAttempt(1, It.IsAny<DateTime>(), It.IsAny<bool>()), Times.Never);
            _books.Verify(b => b.GetBooks(It.IsAny<IEnumerable<int>>()), Times.Never);
        }

        [Test]
        public void does_not_start_when_the_daily_budget_is_already_exhausted()
        {
            _budget.Setup(b => b.CheckBudget(0, 0, null))
                .Returns(GrabBudgetResult.Block(GrabBudgetStopReason.MaxPerDayReached, "day"));

            var result = _subject.Run(null);

            Assert.That(result.Ran, Is.False);
            Assert.That(_searched, Is.Empty);
            _budget.Verify(b => b.RecordBatch(0, 0, 0, GrabBudgetStopReason.MaxPerDayReached, It.IsAny<DateTime?>(), It.IsAny<string>()), Times.Once);
        }

        [Test]
        public void skips_rows_that_hit_the_retry_cap_and_rows_already_in_the_queue()
        {
            _attempts.Setup(a => a.ForBooks(It.IsAny<IEnumerable<int>>())).Returns(new List<MissingSearchAttempt>
            {
                new() { BookId = 1, Attempts = 5, LastAttemptAt = DateTime.UtcNow.AddDays(-2) }
            });
            _queue.Setup(q => q.GetQueue()).Returns(new List<QueueItem> { new() { Book = new Book { Id = 4 } } });

            _subject.Run(null);

            Assert.That(_searched, Is.EquivalentTo(new[] { 2, 3 }));
        }

        [Test]
        public void retains_attempt_history_for_queued_rows_and_skips_pruning_on_a_scoped_run()
        {
            _queue.Setup(q => q.GetQueue()).Returns(new List<QueueItem> { new() { Book = new Book { Id = 4 } } });

            _subject.Run(null);
            _attempts.Verify(a => a.DeleteExcept(It.Is<ICollection<int>>(ids => ids.Contains(4))), Times.Once);

            _subject.Run(BookMediaType.Audiobook);
            _attempts.Verify(a => a.DeleteExcept(It.IsAny<ICollection<int>>()), Times.Once);
        }

        [Test]
        public void revalidates_missing_rows_before_searching_an_author()
        {
            _books.Setup(b => b.GetMissingBookSearchTargets(null, 10))
                .Returns(new List<BookSearchTarget> { new() { BookId = 2, AuthorId = 10 } });

            _subject.Run(null);

            Assert.That(_searched, Is.EqualTo(new[] { 3, 4, 2 }));
            _attempts.Verify(a => a.RecordAttempt(1, It.IsAny<DateTime>(), It.IsAny<bool>()), Times.Never);
        }

        [Test]
        public void honours_max_rows_per_run()
        {
            _config.SetupGet(c => c.MissingSearchMaxRows).Returns(2);

            _subject.Run(null);

            Assert.That(_searched, Is.EqualTo(new[] { 1, 3 }));
        }

        [TestCase(false)]
        [TestCase(true)]
        public void search_errors_abort_after_three_and_only_live_search_counts_attempts(bool dryRun)
        {
            _config.SetupGet(c => c.GrabBudgetDryRun).Returns(dryRun);
            _search.Setup(s => s.BookSearch(It.IsAny<Book>(), It.IsAny<List<Book>>(), false, false, false, false))
                .Throws(new InvalidOperationException("indexer down"));

            var result = _subject.Run(null);

            _attempts.Verify(a => a.RecordAttempt(It.IsAny<int>(), It.IsAny<DateTime>(), false), Times.Exactly(dryRun ? 0 : 3));
            _budget.Verify(b => b.RecordBatch(0, 0, 0, GrabBudgetStopReason.None, It.IsAny<DateTime?>(), result.Message),
                Times.Exactly(dryRun ? 1 : 0));
        }

        [Test]
        public void book_search_service_delegates_only_whole_library_scheduled_runs()
        {
            var scheduled = new Mock<IScheduledMissingSearch>();
            scheduled.Setup(s => s.Run(It.IsAny<BookMediaType?>())).Returns(new ScheduledMissingSearchResult());
            var interactiveProcess = new Mock<IProcessDownloadDecisions>();
            interactiveProcess.Setup(p => p.ProcessCommandDecisions(It.IsAny<List<DownloadDecision>>(), It.IsAny<ScheduledGrabBudget>()))
                .ReturnsAsync(new ProcessedDecisions(new(), new(), new()));
            var service = new BookSearchService(_search.Object, _books.Object, null, _queue.Object, interactiveProcess.Object,
                LogManager.GetLogger("x"), scheduled.Object);

            service.Execute(new MissingBookSearchCommand { Trigger = CommandTrigger.Scheduled });
            scheduled.Verify(s => s.Run(It.IsAny<BookMediaType?>()), Times.Once);

            service.Execute(new MissingBookSearchCommand(10) { Trigger = CommandTrigger.Scheduled });
            service.Execute(new MissingBookSearchCommand { Trigger = CommandTrigger.Manual });
            scheduled.Verify(s => s.Run(It.IsAny<BookMediaType?>()), Times.Once);
            interactiveProcess.Verify(p => p.ProcessCommandDecisions(It.IsAny<List<DownloadDecision>>(), It.IsAny<ScheduledGrabBudget>()), Times.Exactly(6));
        }
    }
}
