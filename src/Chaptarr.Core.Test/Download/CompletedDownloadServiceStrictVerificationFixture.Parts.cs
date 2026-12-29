using System.Collections.Generic;
using System.IO;
using System.Reflection;
using NLog;
using NUnit.Framework;
using NzbDrone.Core.Books;
using NzbDrone.Core.Download;
using NzbDrone.Core.Download.TrackedDownloads;
using NzbDrone.Core.History;
using NzbDrone.Core.MediaFiles;
using NzbDrone.Core.MediaFiles.BookImport;
using NzbDrone.Core.Parser.Model;

namespace Chaptarr.Core.Test.Download
{
    public partial class CompletedDownloadServiceStrictVerificationFixture
    {
        [TestCase(false)]
        [TestCase(true)]
        public void failed_audio_sibling_keeps_the_download_even_with_import_history(bool inHistory)
        {
            var events = new RecordingEventAggregator();
            var history = DispatchProxy.Create<IHistoryService, HistoryServiceProxy>();
            var first = CreateImportedResult(10, 7, "Synthetic Audio");
            var second = new ImportResult(first.ImportDecision, ImportResultType.Skipped, "second part failed");
            var tracked = new TrackedDownload
            {
                DownloadItem = new DownloadClientItem { DownloadId = "multipart", Title = "Synthetic Audio" },
                RemoteBook = new RemoteBook { Books = new List<Book> { first.ImportDecision.Item.Book } },
                State = TrackedDownloadState.Importing
            };
            var subject = new CompletedDownloadService(events, history, new StubProvideImportItemService("/tmp/multipart"),
                new RecordingDownloadedBooksImportService(), new PassthroughDownloadImportModeResolver(),
                new StubTrackedDownloadAlreadyImported { Result = inHistory }, NoopFailedDownloadService.Instance,
                LogManager.GetCurrentClassLogger(), NoopDownloadClientFileSnapshotService.Instance);

            Assert.That(subject.VerifyImport(tracked, new List<ImportResult> { first, second }), Is.False);
            Assert.That(events.Events, Is.Empty);
        }

        [TestCase(false, true, false)]
        [TestCase(true, false, false)]
        [TestCase(true, true, true)]
        public void completion_requires_declared_audio_parts_at_full_size(bool includeSecond, bool fullSize, bool complete)
        {
            var folder = Directory.CreateTempSubdirectory("synthetic-completion-").FullName;
            try
            {
                var first = CreateImportedResult(10, 7, "Synthetic Audio");
                var second = CreateImportedResult(10, 7, "Synthetic Audio");
                var results = new List<ImportResult> { first };
                first.ImportDecision.Item.Path = Path.Combine(folder, "download-part1.mp3");
                second.ImportDecision.Item.Path = Path.Combine(folder, "download-part2.mp3");

                if (includeSecond)
                {
                    results.Add(second);
                }

                foreach (var result in results)
                {
                    var path = result.ImportDecision.Item.Path + ".library.mp3";
                    File.WriteAllText(path, result == second && !fullSize ? "a" : "ab");
                    result.LibraryFile = new BookFile { Path = path, Size = 2 };
                }

                var tracked = new TrackedDownload
                {
                    DownloadItem = new DownloadClientItem
                    {
                        Title = "Synthetic Audio",
                        FilePaths = new List<string> { first.ImportDecision.Item.Path, second.ImportDecision.Item.Path }
                    },
                    RemoteBook = new RemoteBook { Books = new List<Book> { first.ImportDecision.Item.Book } }
                };
                var events = new RecordingEventAggregator();
                var subject = new CompletedDownloadService(events, DispatchProxy.Create<IHistoryService, HistoryServiceProxy>(),
                    new StubProvideImportItemService(folder), new RecordingDownloadedBooksImportService(),
                    new PassthroughDownloadImportModeResolver(), new StubTrackedDownloadAlreadyImported { Result = true },
                    NoopFailedDownloadService.Instance, LogManager.GetCurrentClassLogger(), NoopDownloadClientFileSnapshotService.Instance);

                Assert.That(subject.VerifyImport(tracked, results), Is.EqualTo(complete));
            }
            finally
            {
                Directory.Delete(folder, recursive: true);
            }
        }
    }
}
