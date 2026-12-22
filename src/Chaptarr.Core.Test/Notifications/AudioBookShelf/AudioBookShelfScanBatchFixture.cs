using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Dapper;
using Microsoft.Data.Sqlite;
using Moq;
using NLog;
using NLog.Config;
using NLog.Targets;
using NUnit.Framework;
using NzbDrone.Common.Cache;
using NzbDrone.Core.Books;
using NzbDrone.Core.Datastore;
using NzbDrone.Core.Datastore.Migration.Framework;
using NzbDrone.Core.Jobs;
using NzbDrone.Core.MediaFiles;
using NzbDrone.Core.Notifications;
using NzbDrone.Core.Notifications.AudioBookShelf;
using NzbDrone.Core.RootFolders;
using NzbDrone.Core.ThingiProvider;

namespace Chaptarr.Core.Test.Notifications.AudioBookShelf
{
    [TestFixture]
    public class AudioBookShelfScanBatchFixture
    {
        private string _path;
        private string ConnectionString => new SqliteConnectionStringBuilder { DataSource = _path, Pooling = false }.ToString();
        private AudioBookShelfScanStore _store;
        private Mock<IAudioBookShelfProxy> _proxy;
        private Mock<INotificationRepository> _notifications;
        private AudioBookShelfSettings _settings;
        private NotificationDefinition _definition;
        private LogFactory _logFactory;
        private MemoryTarget _logs;

        [SetUp]
        public void SetUp()
        {
            _path = Path.Combine(TestContext.CurrentContext.WorkDirectory, $"abs_batch_{Guid.NewGuid():N}.db");
            Migrate();
            _store = OpenStore();
            _proxy = new Mock<IAudioBookShelfProxy>(MockBehavior.Strict);
            _notifications = new Mock<INotificationRepository>();
            _settings = new AudioBookShelfSettings { ScanMode = (int)AudioBookShelfScanMode.HourlyBatch, AudiobookLibraryId = "audio", EbookLibraryId = "books" };
            _definition = new NotificationDefinition { Id = 17, Settings = _settings };
            _notifications.Setup(x => x.All()).Returns(() => _definition == null ? [] : [_definition]);
            _logFactory = new LogFactory();
            _logs = new MemoryTarget { Layout = "${level} ${message}" };
            var config = new LoggingConfiguration();
            config.AddRule(LogLevel.Info, LogLevel.Warn, _logs);
            _logFactory.Configuration = config;
        }

        [TearDown]
        public void TearDown()
        {
            _logFactory?.Dispose();
            File.Delete(_path);
        }

        [TestCase(AudioBookShelfScanMode.HourlyBatch, false)]
        [TestCase(AudioBookShelfScanMode.HourlyBatch, true)]
        [TestCase(AudioBookShelfScanMode.LogOnly, false)]
        [TestCase(AudioBookShelfScanMode.LogOnly, true)]
        public void should_record_all_event_types_without_contacting_abs(AudioBookShelfScanMode mode, bool mapped)
        {
            _settings.ScanMode = (int)mode;
            _settings.RemoveMissingItems = true;
            var roots = new Mock<IRootFolderService>();
            if (mapped)
            {
                var folders = new[] { (1, "/audio", "audiobook", "audio"), (2, "/books", "ebook", "books"), (3, "/moved", "audiobook", "moved") };
                _settings.SetLibraryMappings(folders.Select(f => new AudioBookShelfLibraryMapping { RootFolderId = f.Item1, MediaType = f.Item3, LibraryId = f.Item4 }).ToList());
                roots.Setup(x => x.GetBestRootFolder(It.IsAny<string>())).Returns((string path) =>
                    folders.Where(f => path == f.Item2 || path.StartsWith(f.Item2 + "/", StringComparison.Ordinal))
                        .Select(f => new RootFolder { Id = f.Item1, Path = f.Item2 }).FirstOrDefault());
            }

            var subject = new NzbDrone.Core.Notifications.AudioBookShelf.AudioBookShelf(_proxy.Object, null,
                Mock.Of<IPendingProviderSecretService>(), new CacheManager(), roots.Object, null, null,
                _logFactory.GetCurrentClassLogger(), _store) { Definition = _definition };
            var author = new Author { Id = 5, AudiobookRootFolderPath = "/audio", EbookRootFolderPath = "/books" };
            var book = new Book { Id = 8, Author = author, MediaType = BookMediaType.Audiobook };
            var file = new BookFile { Path = "/audio/author/title.m4b", MediaType = "audiobook", Edition = new Edition { BookId = 8 } };
            var moved = new BookFile { Path = "/moved/author/title.m4b", Edition = file.Edition };
            subject.OnReleaseImport(new BookDownloadMessage { Author = author, Book = book, BookFiles = new List<BookFile> { file } });
            subject.OnRename(author, new List<RenamedBookFile> { new RenamedBookFile { PreviousPath = file.Path, BookFile = moved } });
            subject.OnBookFileDelete(new BookFileDeleteMessage { Book = book, BookFile = file });
            subject.OnBookDelete(new BookDeleteMessage(book, true));
            subject.OnAuthorDelete(new AuthorDeleteMessage(author, true));
            subject.OnBookDelete(new BookDeleteMessage(book, false));
            subject.OnAuthorDelete(new AuthorDeleteMessage(author, false));

            _proxy.VerifyNoOtherCalls();
            var batches = OpenStore().Pending().ToDictionary(x => x.LibraryId);
            var audio = batches["audio"];
            Assert.That((batches.Count, audio.Imports, audio.Renames, audio.Deletes, audio.BookIds.Single(), audio.AuthorIds.Single()),
                Is.EqualTo((mapped ? 3 : 2, 1, 1, 3, 8, 5)));
            Assert.That(batches["books"].Deletes, Is.EqualTo(1));
            var movedBatch = batches.GetValueOrDefault("moved");
            Assert.That((movedBatch?.Renames, movedBatch?.BookIds.Single()), Is.EqualTo(mapped ? (1, 8) : ((int?)null, (int?)null)));
        }

        [TestCase(false)]
        [TestCase(true)]
        public void should_scan_once_per_library_and_purge_only_eligible_deletes_after_the_scan(bool removeMissing)
        {
            _settings.RemoveMissingItems = removeMissing;
            Record("audio", AudioBookShelfScanEvent.Import);
            Record("audio", AudioBookShelfScanEvent.Delete);
            Record("books", AudioBookShelfScanEvent.Rename);
            var calls = new List<string>();
            _proxy.Setup(x => x.ScanLibrary(_settings, It.IsAny<string>())).Callback<AudioBookShelfSettings, string>((_, id) => calls.Add(id));
            _proxy.Setup(x => x.RemoveItemsWithIssues(_settings, "audio")).Callback(() => calls.Add("purge"));

            Flush();
            Flush();
            Assert.That(calls.Take(2), Is.EquivalentTo(new[] { "audio", "books" }));
            Assert.That(calls.Skip(2), Is.EqualTo(removeMissing ? new[] { "purge" } : Array.Empty<string>()));
            Assert.That(_store.Pending(), Is.Empty);
        }

        [Test]
        public void should_keep_only_failed_libraries_and_events_that_arrive_during_a_scan()
        {
            Record("failed", AudioBookShelfScanEvent.Delete);
            Record("audio", AudioBookShelfScanEvent.Import);
            Record("books", AudioBookShelfScanEvent.Import);
            _proxy.Setup(x => x.ScanLibrary(_settings, "failed")).Throws(new InvalidOperationException());
            _proxy.Setup(x => x.ScanLibrary(_settings, "audio")).Callback(() => Record("audio", AudioBookShelfScanEvent.Rename, 9));
            _proxy.Setup(x => x.ScanLibrary(_settings, "books"));

            Flush();

            var batches = _store.Pending().ToDictionary(x => x.LibraryId);
            Assert.That(batches.Keys, Is.EquivalentTo(new[] { "audio", "failed" }));
            Assert.That((batches["audio"].Imports, batches["audio"].Renames, batches["audio"].BookIds.Single()), Is.EqualTo((0, 1, 9)));
            Assert.That(batches["failed"].Deletes, Is.EqualTo(1));
            _proxy.Verify(x => x.ScanLibrary(_settings, "failed"), Times.Once);
            Assert.That(_logs.Logs.Single(), Does.StartWith("Warn [abs-batch]").And.Contain("failed"));
        }

        [Test]
        public void should_log_once_with_bounded_book_ids_and_clear_without_contacting_abs()
        {
            _settings.ScanMode = (int)AudioBookShelfScanMode.LogOnly;
            _settings.RemoveMissingItems = true;
            foreach (var id in Enumerable.Range(1, 24))
            {
                Record("audio", AudioBookShelfScanEvent.Import, id);
            }
            Record("audio", AudioBookShelfScanEvent.Rename, 24);
            Record("audio", AudioBookShelfScanEvent.Delete, 24);
            Flush();
            Flush();

            Assert.That(_logs.Logs.Single(), Is.EqualTo(
                $"Info [abs-batch] would scan library audio (26 events: import 24, rename 1, delete 1; books {string.Join(", ", Enumerable.Range(5, 20))})"));
            Assert.That(_store.Pending(), Is.Empty);
            _proxy.VerifyNoOtherCalls();
        }

        [TestCase(false)]
        [TestCase(true)]
        public void should_drop_pending_rows_for_immediate_or_deleted_definitions(bool deleted)
        {
            Record("audio", AudioBookShelfScanEvent.Import);
            _settings.ScanMode = (int)AudioBookShelfScanMode.Immediate;
            _definition = deleted ? null : _definition;
            Flush();

            Assert.That((_store.Pending().Count, _logs.Logs.Single().Contains("dropping pending library audio")), Is.EqualTo((0, true)));
        }

        [Test]
        public void should_preserve_unique_pending_rows_when_migration_is_reapplied()
        {
            Record("audio", AudioBookShelfScanEvent.Import);
            Record("AUDIO", AudioBookShelfScanEvent.Import);
            using var db = OpenConnection();
            db.Execute("DELETE FROM VersionInfo WHERE Version = 134");
            Migrate();
            Assert.That(OpenStore().Pending().Single().Imports, Is.EqualTo(2));
            Assert.That(db.QuerySingle<int>("SELECT Version FROM VersionInfo WHERE Version = 134"), Is.EqualTo(134));
        }

        [Test]
        public void should_record_rename_without_book_id_when_edition_has_disappeared()
        {
            _settings.ScanMode = (int)AudioBookShelfScanMode.LogOnly;
            var editions = new Mock<IEditionService>();
            editions.Setup(x => x.GetEdition(42)).Throws(new ModelNotFoundException(typeof(Edition), 42));
            var subject = new NzbDrone.Core.Notifications.AudioBookShelf.AudioBookShelf(_proxy.Object, null,
                Mock.Of<IPendingProviderSecretService>(), new CacheManager(), Mock.Of<IRootFolderService>(), null, editions.Object,
                _logFactory.GetCurrentClassLogger(), _store) { Definition = _definition };
            var author = new Author { Id = 5, AudiobookRootFolderPath = "/audio" };
            subject.OnRename(author, new List<RenamedBookFile>
            {
                new() { PreviousPath = "/audio/author/old.m4b", BookFile = new BookFile { Path = "/audio/author/new.m4b", EditionId = 42 } }
            });

            Assert.That(_store.Pending().Single().BookIds, Is.Empty);
            Flush();
            Assert.That(_logs.Logs.Single(), Is.EqualTo("Info [abs-batch] would scan library audio (1 events: import 0, rename 1, delete 0; books none)"));
            _proxy.VerifyNoOtherCalls();
        }

        [Test]
        public void should_allow_completion_when_the_snapshot_was_already_removed()
        {
            Record("audio", AudioBookShelfScanEvent.Import);
            var snapshot = _store.Pending().Single();
            _store.Complete(snapshot);
            _store.Complete(snapshot);
            Assert.That(_store.Pending(), Is.Empty);
        }

        private void Migrate() => new MigrationController(LogManager.GetCurrentClassLogger(), null)
            .Migrate(ConnectionString, new MigrationContext(MigrationType.Main, 134), DatabaseType.SQLite);

        private AudioBookShelfScanStore OpenStore() => new AudioBookShelfScanStore(new MainDatabase(new Database("test", OpenConnection)));

        private SqliteConnection OpenConnection()
        {
            var connection = new SqliteConnection(ConnectionString);
            connection.Open();
            return connection;
        }

        private void Record(string library, AudioBookShelfScanEvent kind, int bookId = 8) =>
            _store.Record(_definition.Id, library, kind, new[] { bookId }, 5);

        private void Flush() => new AudioBookShelfScanBatchService(OpenStore(), _notifications.Object, _proxy.Object, _logFactory.GetCurrentClassLogger())
            .Execute(new FlushAudioBookShelfScansCommand());
    }
}
