using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;
using Moq;
using NLog;
using NLog.Config;
using NLog.Targets;
using NUnit.Framework;
using NzbDrone.Core.Books;
using NzbDrone.Core.Configuration;
using NzbDrone.Core.DecisionEngine;
using NzbDrone.Core.Download;
using NzbDrone.Core.Download.Clients;
using NzbDrone.Core.Download.GrabBudget;
using NzbDrone.Core.Download.Pending;
using NzbDrone.Core.Indexers;
using NzbDrone.Core.Parser.Model;
using NzbDrone.Core.Qualities;
using NzbDrone.Core.RootFolders;
using NzbDrone.Core.Tags;

namespace Chaptarr.Core.Test.Download
{
    [TestFixture]
    public partial class ProcessDownloadDecisionsFixture
    {
        [Test]
        public async Task should_only_grab_one_release_per_book_row_even_when_second_release_is_unknown_text()
        {
            var downloadService = new RecordingDownloadService();
            var subject = new ProcessDownloadDecisions(
                downloadService,
                new IdentityPrioritizer(),
                new NoopPendingReleaseService(),
                ConfigServiceTestProxy.Create(),
                new RecordingLegacyIdentityMapService(),
                LogManager.GetLogger("ProcessDownloadDecisionsFixture"));

            var book = new Book { Id = 5792, Title = "Best Served Cold", MediaType = BookMediaType.Ebook };
            var first = BuildDecision(book, "Best Served Cold", Quality.AZW3);
            var duplicateUnknown = BuildDecision(book, "Joe Abercrombie - The First Law Trilogy & Best Served Cold", Quality.Unknown);

            var result = await subject.ProcessDecisions(new List<DownloadDecision> { first, duplicateUnknown });

            Assert.That(result.Grabbed, Has.Count.EqualTo(1));
            Assert.That(downloadService.Downloaded, Has.Count.EqualTo(1));
            Assert.That(downloadService.Downloaded[0].ParsedBookInfo.Quality.Quality, Is.EqualTo(Quality.AZW3));
        }

        [Test]
        public async Task bookshelf_compatibility_should_only_grab_one_release_for_a_split_legacy_work()
        {
            var downloadService = new RecordingDownloadService();
            var identityMap = new RecordingLegacyIdentityMapService
            {
                Mappings = new List<BookshelfLegacyIdentityMapEntry>
                {
                    new() { Source = "BookshelfNG", EntityType = "Book", SourceId = 5792, TargetId = 101, MediaType = (int)BookMediaType.Audiobook },
                    new() { Source = "BookshelfNG", EntityType = "Book", SourceId = 5792, TargetId = 102, MediaType = (int)BookMediaType.Ebook }
                }
            };
            var subject = new ProcessDownloadDecisions(
                downloadService,
                new IdentityPrioritizer(),
                new NoopPendingReleaseService(),
                ConfigServiceTestProxy.Create(bookshelfMatchCompatibility: true),
                identityMap,
                LogManager.GetLogger("ProcessDownloadDecisionsFixture"));
            var audiobook = BuildDecision(new Book { Id = 101, Title = "Best Served Cold", MediaType = BookMediaType.Audiobook }, "Best Served Cold Audiobook", Quality.MP3);
            var ebook = BuildDecision(new Book { Id = 102, Title = "Best Served Cold", MediaType = BookMediaType.Ebook }, "Best Served Cold Ebook", Quality.EPUB);

            var result = await subject.ProcessDecisions(new List<DownloadDecision> { audiobook, ebook });

            Assert.Multiple(() =>
            {
                Assert.That(result.Grabbed, Has.Count.EqualTo(1));
                Assert.That(downloadService.Downloaded, Has.Count.EqualTo(1));
                Assert.That(downloadService.Downloaded[0].Release.Title, Is.EqualTo("Best Served Cold Audiobook"));
            });
        }

        [Test]
        public async Task native_mode_should_keep_split_format_rows_independent()
        {
            var downloadService = new RecordingDownloadService();
            var identityMap = new RecordingLegacyIdentityMapService
            {
                Mappings = new List<BookshelfLegacyIdentityMapEntry>
                {
                    new() { Source = "BookshelfNG", EntityType = "Book", SourceId = 5792, TargetId = 101, MediaType = (int)BookMediaType.Audiobook },
                    new() { Source = "BookshelfNG", EntityType = "Book", SourceId = 5792, TargetId = 102, MediaType = (int)BookMediaType.Ebook }
                }
            };
            var subject = new ProcessDownloadDecisions(
                downloadService,
                new IdentityPrioritizer(),
                new NoopPendingReleaseService(),
                ConfigServiceTestProxy.Create(bookshelfMatchCompatibility: false),
                identityMap,
                LogManager.GetLogger("ProcessDownloadDecisionsFixture"));
            var audiobook = BuildDecision(new Book { Id = 101, Title = "Best Served Cold", MediaType = BookMediaType.Audiobook }, "Best Served Cold Audiobook", Quality.MP3);
            var ebook = BuildDecision(new Book { Id = 102, Title = "Best Served Cold", MediaType = BookMediaType.Ebook }, "Best Served Cold Ebook", Quality.EPUB);

            var result = await subject.ProcessDecisions(new List<DownloadDecision> { audiobook, ebook });

            Assert.Multiple(() =>
            {
                Assert.That(result.Grabbed, Has.Count.EqualTo(2));
                Assert.That(downloadService.Downloaded, Has.Count.EqualTo(2));
            });
        }

        [Test]
        public async Task central_mam_slot_race_should_return_the_release_to_the_existing_pending_queue()
        {
            var pending = new RecordingPendingReleaseService();
            var subject = new ProcessDownloadDecisions(
                new MamSlotBlockedDownloadService(),
                new IdentityPrioritizer(),
                pending,
                ConfigServiceTestProxy.Create(),
                new RecordingLegacyIdentityMapService(),
                LogManager.GetLogger("ProcessDownloadDecisionsFixture"));
            var decision = BuildDecision(new Book { Id = 5792, Title = "Book", MediaType = BookMediaType.Ebook }, "Book", Quality.EPUB);

            var result = await subject.ProcessDecision(decision, null);

            Assert.Multiple(() =>
            {
                Assert.That(result, Is.EqualTo(ProcessedDecisionResult.Pending));
                Assert.That(pending.Added.Single().Decision, Is.SameAs(decision));
                Assert.That(pending.Added.Single().Reason, Is.EqualTo(PendingReleaseReason.Delay));
            });
        }

        [Test]
        public async Task existing_torrent_should_be_skipped_without_adding_it_to_pending()
        {
            var downloadService = new RecordingDownloadService
            {
                DownloadException = new ExistingTorrentFoundException(
                    "Test client",
                    new DownloadClientItem { DownloadId = "abcdef123456", Title = "Already queued" })
            };
            var pending = new RecordingPendingReleaseService();
            var subject = new ProcessDownloadDecisions(
                downloadService,
                new IdentityPrioritizer(),
                pending,
                ConfigServiceTestProxy.Create(),
                new RecordingLegacyIdentityMapService(),
                LogManager.GetLogger("ProcessDownloadDecisionsFixture"));
            var decision = BuildDecision(
                new Book { Id = 5792, Title = "Book", MediaType = BookMediaType.Audiobook },
                "Book release",
                Quality.MP3);

            var result = await subject.ProcessDecision(decision, null);

            Assert.Multiple(() =>
            {
                Assert.That(result, Is.EqualTo(ProcessedDecisionResult.Skipped));
                Assert.That(pending.Added, Is.Empty);
            });
        }

        [TestCase(AudiobookShelfRoutingMode.Off)]
        [TestCase(AudiobookShelfRoutingMode.LogOnly)]
        [TestCase(AudiobookShelfRoutingMode.Enforce)]
        [TestCase(AudiobookShelfRoutingMode.LogOnly, true)]
        public async Task shelf_diagnostics_preserve_dry_run_push_and_real_grab_outcomes(AudiobookShelfRoutingMode mode, bool routingFailure = false)
        {
            using var logFactory = new LogFactory();
            var logs = new MemoryTarget { Layout = "${level} ${message}" };
            var logging = new LoggingConfiguration();
            logging.AddRuleForAllLevels(logs);
            logFactory.Configuration = logging;
            var logger = logFactory.GetCurrentClassLogger();

            var config = new Mock<IConfigService>();
            config.SetupGet(x => x.AudiobookShelfRoutingMode).Returns(mode);
            config.SetupGet(x => x.AudiobookShelfRootFolderIds).Returns("1");
            config.SetupGet(x => x.GrabBudgetEnabled).Returns(true);
            config.SetupGet(x => x.GrabBudgetDryRun).Returns(true);
            config.SetupGet(x => x.GrabBudgetMaxPerRun).Returns(5);
            var roots = new Mock<IRootFolderService>();
            var path = System.IO.Path.GetFullPath("Audio Shelf");
            if (routingFailure)
            {
                roots.Setup(x => x.All()).Throws<InvalidOperationException>();
            }
            else
            {
                roots.Setup(x => x.All()).Returns(new List<RootFolder> { new() { Id = 1, Path = path } });
            }

            var tags = new Mock<ITagRepository>();
            var router = new AudiobookShelfRouter(config.Object, roots.Object, tags.Object, logger);
            var budget = new Mock<IGrabBudgetService>();
            budget.Setup(x => x.CheckBudget(It.IsAny<int>(), It.IsAny<int>(), null, It.IsAny<int>())).Returns(GrabBudgetResult.Allow());
            budget.Setup(x => x.ReserveGrab(It.IsAny<int>(), It.IsAny<int>(), false)).Returns((GrabBudgetResult.Allow(), null));
            var downloads = new RecordingDownloadService();
            var subject = new ProcessDownloadDecisions(downloads, new IdentityPrioritizer(), new NoopPendingReleaseService(),
                config.Object, null, logger, budget.Object, shelfRouter: router);
            var decision = BuildDecision(new Book { Id = 81, LanguageCode = "en" }, "Audio Release", Quality.MP3, path);
            decision.RemoteBook.Release.Indexer = "Audio Find";
            var another = BuildDecision(new Book { Id = 82, LanguageCode = "en" }, "Second Release", Quality.MP3, path);
            another.RemoteBook.Release.Indexer = "Audio Find";

            var dryRun = await subject.ProcessDecisions(new() { decision, another });
            var push = await subject.ProcessDecision(decision, null);
            Assert.That(dryRun.WouldGrabCount, Is.EqualTo(2));
            Assert.That(push, Is.EqualTo(ProcessedDecisionResult.Skipped));
            Assert.That(downloads.Downloaded, Is.Empty);

            var enabled = mode != AudiobookShelfRoutingMode.Off && !routingFailure;
            var fields = enabled ? " lang=en audience=adult src=metadata" : "";
            string Suffix(int bookId, bool detail) => enabled
                ? $"{fields}{(detail ? " protocol=torrent indexer=Audio%20Find" : "")} author=38 book={bookId} shelf={System.Text.Json.JsonSerializer.Serialize(path)}"
                : "";
            var detail = "[would grab] Audio Release" + Suffix(81, true);
            var batchDetail = detail + "\n[would grab] Second Release" + Suffix(82, true);
            budget.Verify(x => x.RecordBatch(2, 0, 0, GrabBudgetStopReason.None, It.IsAny<DateTime?>(),
                batchDetail), Times.Once);
            budget.Verify(x => x.RecordBatch(1, 0, 0, GrabBudgetStopReason.None, It.IsAny<DateTime?>(), detail), Times.Once);
            Assert.That(logs.Logs, Does.Contain("Info [dry-run] would grab 'Audio Release' (author 38/book 81, 1 of 5)" + Suffix(81, false)));
            Assert.That(logs.Logs.Count(line => line.StartsWith("Warn [shelf-routing]")), Is.EqualTo(routingFailure ? 2 : 0));

            config.SetupGet(x => x.GrabBudgetDryRun).Returns(false);
            var real = await subject.ProcessDecision(decision, null);
            Assert.That(real, Is.EqualTo(ProcessedDecisionResult.Grabbed));
            Assert.That(downloads.Downloaded, Is.EqualTo(new[] { decision.RemoteBook }));
            Assert.That(logs.Logs, Does.Contain(enabled
                ? "Info Grabbing from Indexer Audio Find at priority 0. 'Audio Release'" + Suffix(81, false)
                : "Trace Grabbing from Indexer Audio Find at priority 0."));
            if (mode == AudiobookShelfRoutingMode.Off)
            {
                roots.Verify(x => x.All(), Times.Never);
                tags.Verify(x => x.All(), Times.Never);
            }
        }

        [TestCase(55, 0)]
        [TestCase(1000, 0)]
        [TestCase(1001, 2)]
        [TestCase(55, 949)]
        public async Task dry_run_records_release_details_up_to_the_shared_line_limit(int wouldGrab, int skipped)
        {
            var config = new Mock<IConfigService>();
            config.SetupGet(x => x.GrabBudgetEnabled).Returns(true);
            config.SetupGet(x => x.GrabBudgetDryRun).Returns(true);
            var budget = new Mock<IGrabBudgetService>();
            var blocked = GrabBudgetResult.Block(GrabBudgetStopReason.MaxPerRunReached, "limit");
            budget.Setup(x => x.CheckBudget(It.IsAny<int>(), It.IsAny<int>(), null, It.IsAny<int>()))
                .Returns((int count, int queue, DateTime? now, int extra) => count < wouldGrab ? GrabBudgetResult.Allow() : blocked);
            var path = System.IO.Path.GetFullPath("Audio Shelf");
            var router = new Mock<IAudiobookShelfRouter>();
            router.Setup(x => x.GetRouting()).Returns(new AudiobookShelfRouting(new[] { new RootFolder { Id = 1, Path = path } },
                null, null, null, null));
            var downloads = new RecordingDownloadService();
            var subject = new ProcessDownloadDecisions(downloads, new IdentityPrioritizer(), new NoopPendingReleaseService(),
                config.Object, null, LogManager.GetCurrentClassLogger(), budget.Object, shelfRouter: router.Object);
            var decisions = Enumerable.Range(1, wouldGrab + skipped).Select(id =>
            {
                var decision = BuildDecision(new Book { Id = id, LanguageCode = "en", MediaType = BookMediaType.Audiobook }, $"Release {id}", Quality.MP3, path);
                decision.RemoteBook.Release.Indexer = "Audio Find";
                return decision;
            }).ToList();
            var stop = skipped == 0 ? GrabBudgetStopReason.None : blocked.StopReason;
            string details = null;
            budget.Setup(x => x.RecordBatch(wouldGrab, skipped, 0, stop, It.IsAny<DateTime?>(), It.IsAny<string>()))
                .Callback((int grabbed, int omitted, int failed, GrabBudgetStopReason reason, DateTime? started, string value) => details = value);

            var result = await subject.ProcessDecisions(decisions);

            var shelf = System.Text.Json.JsonSerializer.Serialize(path);
            var expected = Enumerable.Range(1, wouldGrab + skipped).Take(1000).Select(id => id <= wouldGrab
                ? $"[would grab] Release {id} lang=en audience=adult src=metadata protocol=torrent indexer=Audio%20Find author=38 book={id} shelf={shelf}"
                : $"[skipped: MaxPerRunReached] Release {id}").ToList();
            if (wouldGrab + skipped > 1000)
            {
                expected.Add($"[truncated] {wouldGrab + skipped - 1000} line(s) omitted");
            }

            Assert.That(result.WouldGrabCount, Is.EqualTo(wouldGrab));
            Assert.That(downloads.Downloaded, Is.Empty);
            Assert.That(details?.Split('\n'), Is.EqualTo(expected));
        }

        private static DownloadDecision BuildDecision(Book book, string title, Quality quality, string audiobookRoot = null)
        {
            var author = new Author { Id = 38, Name = "Example Writer", AudiobookRootFolderPath = audiobookRoot };
            return new DownloadDecision(new RemoteBook
            {
                Author = author,
                Books = new List<Book> { book },
                Release = new ReleaseInfo
                {
                    Title = title,
                    DownloadProtocol = DownloadProtocol.Torrent,
                    PublishDate = DateTime.UtcNow
                },
                ParsedBookInfo = new ParsedBookInfo
                {
                    Quality = new QualityModel(quality)
                }
            });
        }

        private sealed class RecordingDownloadService : IDownloadService
        {
            public List<RemoteBook> Downloaded { get; } = new();
            public Exception DownloadException { get; set; }

            public Task DownloadReport(RemoteBook remoteBook, int? downloadClientId)
            {
                if (DownloadException != null)
                {
                    return Task.FromException(DownloadException);
                }

                Downloaded.Add(remoteBook);
                return Task.CompletedTask;
            }

            public Task AdoptExistingTorrent(RemoteBook remoteBook, int? downloadClientId)
            {
                return Task.CompletedTask;
            }
        }

        private sealed class MamSlotBlockedDownloadService : IDownloadService
        {
            public Task DownloadReport(RemoteBook remoteBook, int? downloadClientId)
            {
                throw new MamUnsatisfiedSlotsUnavailableException("MAM safety pause");
            }

            public Task AdoptExistingTorrent(RemoteBook remoteBook, int? downloadClientId)
            {
                throw new NotSupportedException();
            }
        }

        private sealed class IdentityPrioritizer : IPrioritizeDownloadDecision
        {
            public List<DownloadDecision> PrioritizeDecisions(List<DownloadDecision> decisions)
            {
                return decisions;
            }
        }

        private sealed class RecordingLegacyIdentityMapService : IBookshelfLegacyIdentityMapService
        {
            public List<BookshelfLegacyIdentityMapEntry> Mappings { get; set; } = new();

            public List<BookshelfLegacyIdentityMapEntry> GetMappings(string entityType, IEnumerable<int> sourceIds)
            {
                return new List<BookshelfLegacyIdentityMapEntry>();
            }

            public List<BookshelfLegacyIdentityMapEntry> GetMappingsByTargetIds(string entityType, IEnumerable<int> targetIds)
            {
                var ids = targetIds.ToHashSet();
                return Mappings.Where(mapping => mapping.EntityType == entityType && ids.Contains(mapping.TargetId)).ToList();
            }

            public List<int> ResolveBookIds(IEnumerable<int> sourceIds, BookMediaType? mediaType = null)
            {
                return new List<int>();
            }
        }

        private class NoopPendingReleaseService : IPendingReleaseService
        {
            public virtual void Add(DownloadDecision decision, PendingReleaseReason reason) { }
            public void AddMany(List<Tuple<DownloadDecision, PendingReleaseReason>> decisions) { }
            public List<ReleaseInfo> GetPending() => new();
            public List<RemoteBook> GetPendingRemoteBooks(int authorId) => new();
            public List<NzbDrone.Core.Queue.Queue> GetPendingQueue() => new();
            public NzbDrone.Core.Queue.Queue FindPendingQueueItem(int queueId) => null;
            public void RemovePendingQueueItems(int queueId) { }
            public RemoteBook OldestPendingRelease(int authorId, int[] bookIds) => null;
        }

        private sealed class RecordingPendingReleaseService : NoopPendingReleaseService
        {
            public List<(DownloadDecision Decision, PendingReleaseReason Reason)> Added { get; } = new();

            public override void Add(DownloadDecision decision, PendingReleaseReason reason)
            {
                Added.Add((decision, reason));
            }
        }
    }
}
