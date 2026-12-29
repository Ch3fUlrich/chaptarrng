using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Threading;
using Moq;
using NLog;
using NUnit.Framework;
using NzbDrone.Common.Disk;
using NzbDrone.Core.Books;
using NzbDrone.Core.Books.Services;
using NzbDrone.Core.Download;
using NzbDrone.Core.Download.TrackedDownloads;
using NzbDrone.Core.Extras;
using NzbDrone.Core.History;
using NzbDrone.Core.MediaFiles;
using NzbDrone.Core.MediaFiles.BookImport;
using NzbDrone.Core.Messaging.Commands;
using NzbDrone.Core.Parser.Model;
using NzbDrone.Core.Profiles.Qualities;
using NzbDrone.Core.Qualities;
using NzbDrone.Core.RootFolders;

namespace Chaptarr.Core.Test.MediaFiles
{
    public partial class ImportApprovedBooksAdditionalCopyFixture
    {
        [TestCase("ordinary")]
        [TestCase("pinned")]
        [TestCase("converted")]
        [TestCase("truncated")]
        [TestCase("changed-source")]
        public void download_retry_recovers_a_commit_after_removing_one_source(string scenario)
        {
            var temp = Directory.CreateTempSubdirectory("example-import-retry-").FullName;
            try
            {
                var source = Directory.CreateDirectory(Path.Combine(temp, "download")).FullName;
                var shelf = Directory.CreateDirectory(Path.Combine(temp, "shelf")).FullName;
                var (author, book, edition) = ExampleRetryBook(shelf, pinned: scenario == "pinned");
                var media = new StubMediaFileService();
                var mover = ExampleRetryMover(shelf);
                var disk = CreateDiskProviderProxy();
                var importer = ExampleRetryImporter(book, edition, media, mover, disk);
                var decisions = MultiPartDecisions(source, author, book, edition, 2);
                var paths = decisions.Select(decision => decision.Item.Path).ToList();
                foreach (var decision in decisions)
                {
                    decision.Item.Size = new FileInfo(decision.Item.Path).Length;
                    decision.Item.Modified = File.GetLastWriteTimeUtc(decision.Item.Path);
                }

                if (scenario == "converted")
                {
                    var merged = decisions[0].Item;
                    merged.Path = Path.Combine(temp, "generated.m4b");
                    File.WriteAllText(merged.Path, "example converted audiobook");
                    merged.Size = new FileInfo(merged.Path).Length;
                    merged.Modified = File.GetLastWriteTimeUtc(merged.Path);
                    merged.Quality = new QualityModel(Quality.M4B);
                    merged.IsGeneratedConversion = true;
                    merged.GeneratedConversionSourcePaths = paths;
                    merged.GeneratedConversionOutputSize = merged.Size;
                    decisions.RemoveAt(1);
                }

                var download = new DownloadClientItem
                {
                    DownloadId = "example-recovery",
                    DownloadClientInfo = new DownloadClientItemClientInfo { Id = 8 },
                    FilePaths = paths,
                    FileListConfidence = DownloadClientFileListConfidence.Authoritative,
                    CanMoveFiles = true
                };
                var initial = importer.Import(decisions, replaceExisting: true, downloadClientItem: download, importMode: ImportMode.Copy);
                Assert.That(initial.Select(result => result.Result), Is.All.EqualTo(ImportResultType.Imported));
                var written = media.FilesByBook.ToDictionary(file => file.Path, file => File.ReadAllText(file.Path));

                // Recreate the disk state at the interruption between unlinking source files.
                File.Delete(paths[0]);
                if (scenario == "truncated")
                {
                    File.WriteAllText(media.FilesByBook[0].Path, "x");
                }
                else if (scenario == "changed-source")
                {
                    File.AppendAllText(paths[1], "changed");
                }

                var downloadDisk = new Mock<IDiskProvider>();
                downloadDisk.Setup(provider => provider.FolderExists(source)).Returns(true);
                downloadDisk.Setup(provider => provider.GetDirectoryInfo(source))
                    .Returns(new System.IO.Abstractions.FileSystem().DirectoryInfo.New(source));
                downloadDisk.Setup(provider => provider.FileExists(It.IsAny<string>())).Returns((string path) => File.Exists(path));
                var retry = new DownloadedBooksImportService(downloadDisk.Object, Proxy<IDiskScanService>(), null,
                    new StubMetadataTagService(), ExampleRetryImporter(book, edition, media, mover, disk),
                    Proxy<IBookService>(), Proxy<IAuthorService>(), Proxy<IEditionService>(),
                    null, Proxy<IAuthorLibraryService>(), null, ConfigServiceTestProxy.Create(),
                    Proxy<IHistoryService>(), new NoOpEventAggregator(), null, new StubMediaInfoExtractor(),
                    LogManager.GetCurrentClassLogger());
                var remote = new RemoteBook { Author = author, Books = new List<Book> { book } };
                var results = retry.ProcessPath(source, ImportMode.Move, author, download, remote);

                if (scenario is "truncated" or "changed-source")
                {
                    Assert.That(results.Select(result => result.Result), Has.None.EqualTo(ImportResultType.Imported));
                    Assert.That(File.Exists(paths[1]), Is.True);
                }
                else
                {
                    Assert.That(results.Select(result => result.Result), Is.All.EqualTo(ImportResultType.Imported));
                    var tracked = new TrackedDownload { DownloadItem = download, RemoteBook = remote };
                    var completion = new CompletedDownloadService(new NoOpEventAggregator(), null, null, retry,
                        null, null, null, LogManager.GetCurrentClassLogger(), Mock.Of<IDownloadClientFileSnapshotService>());
                    Assert.That(completion.VerifyImport(tracked, results), Is.True);
                    Assert.That(tracked.State, Is.EqualTo(TrackedDownloadState.Imported));
                    Assert.That(File.Exists(paths[1]), Is.False);
                    Assert.That(written.All(entry => File.ReadAllText(entry.Key) == entry.Value), Is.True);
                }

                Assert.That(mover.CopyCalls + mover.MoveCalls, Is.EqualTo(written.Count));
            }
            finally
            {
                Directory.Delete(temp, recursive: true);
            }
        }

        [Test]
        [Platform("Linux")]
        public void retry_accepts_a_committed_hard_link_after_its_timestamp_changes()
        {
            var temp = Directory.CreateTempSubdirectory("example-hardlink-retry-").FullName;
            try
            {
                var source = Directory.CreateDirectory(Path.Combine(temp, "download")).FullName;
                var shelf = Directory.CreateDirectory(Path.Combine(temp, "shelf")).FullName;
                var (author, book, edition) = ExampleRetryBook(shelf);
                var media = new StubMediaFileService();
                var mover = ExampleRetryMover(shelf);
                var disk = CreateDiskProviderProxy();
                var importer = ExampleRetryImporter(book, edition, media, mover, disk);
                var decisions = MultiPartDecisions(source, author, book, edition, 2);
                foreach (var decision in decisions)
                {
                    decision.Item.Size = new FileInfo(decision.Item.Path).Length;
                    decision.Item.Modified = File.GetLastWriteTimeUtc(decision.Item.Path);
                }

                using var interrupted = new CancellationTokenSource();
                media.AfterAdd = interrupted.Cancel;
                importer.Import(decisions, replaceExisting: true, importMode: ImportMode.Copy, cancellationToken: interrupted.Token);
                media.AfterAdd = null;
                var part = decisions[0].Item;
                var libraryPath = media.FilesByBook.Single().Path;
                File.Delete(part.Path);
                var realDisk = new NzbDrone.Mono.Disk.DiskProvider(null, null, null, LogManager.GetCurrentClassLogger());
                Assert.That(realDisk.TryCreateHardLink(libraryPath, part.Path), Is.True);
                File.SetLastWriteTimeUtc(libraryPath, new DateTime(2001, 1, 1, 0, 0, 0, DateTimeKind.Utc));
                part.Modified = File.GetLastWriteTimeUtc(part.Path);

                var results = ExampleRetryImporter(book, edition, media, mover, disk)
                    .Import(decisions, replaceExisting: true, importMode: ImportMode.Copy);

                Assert.That(results.Select(result => result.Result), Is.All.EqualTo(ImportResultType.Imported));
                Assert.That(media.FilesByBook, Has.Count.EqualTo(2));
                Assert.That(mover.CopyCalls, Is.EqualTo(2));
            }
            finally
            {
                Directory.Delete(temp, recursive: true);
            }
        }

        private static (Author Author, Book Book, Edition Edition) ExampleRetryBook(string shelf, bool pinned = false)
        {
            var (profile, author, book, edition) = CreateAudiobookConversionGraph(700);
            profile.ConvertToQualityId = null;
            author.Name = "Example Writer";
            author.AudiobookRootFolderPath = shelf;
            author.AudiobookPath = Path.Combine(shelf, author.Name);
            book.Title = edition.Title = "Example Audiobook";
            book.TitleSlug = "example-audiobook";
            book.AnyEditionOk = !pinned;
            book.Editions = new List<Edition> { edition };
            edition.Monitored = pinned;
            edition.ForeignEditionId = "example-edition";
            edition.NarratorNames = new List<string> { "Example Narrator" };
            return (author, book, edition);
        }

        private static StubMoveBookFiles ExampleRetryMover(string shelf) => new StubMoveBookFiles
        {
            TransferFilesOnDisk = true,
            DestinationFor = file => Path.Combine(shelf, Path.GetFileName(file.Path))
        };

        private static ImportApprovedBooks ExampleRetryImporter(Book book, Edition edition, StubMediaFileService media,
            StubMoveBookFiles mover, IDiskProvider disk, IRootFolderService roots = null)
        {
            var (books, _) = CreateBookService(new List<Book> { book });
            return new ImportApprovedBooks(media, new StubMetadataTagService(), new StubMediaInfoExtractor(),
                Proxy<IAuthorService>(), books, CreateEditionService(new List<Edition> { edition }), new StubRecycleBinProvider(),
                Proxy<IExtraService>(), mover, Proxy<IHistoryService>(), Proxy<NzbDrone.Core.Download.History.IDownloadHistoryService>(),
                new NoOpEventAggregator(), Proxy<IManageCommandQueue>(), Proxy<ISeriesBookLinkService>(), Proxy<ISeriesService>(),
                Proxy<IQualityProfileService>(), null, LogManager.GetCurrentClassLogger(), diskProvider: disk, rootFolderService: roots,
                configService: CreateConfigService(allowLibraryChanges: false));
        }
    }
}
