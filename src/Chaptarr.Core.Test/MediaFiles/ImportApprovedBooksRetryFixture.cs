using System.Collections.Generic;
using System.IO;
using System.Linq;
using Moq;
using NLog;
using NUnit.Framework;
using NzbDrone.Common.Disk;
using NzbDrone.Core.Books.Calibre;
using NzbDrone.Core.MediaFiles;
using NzbDrone.Core.MediaFiles.BookImport;
using NzbDrone.Core.Qualities;
using NzbDrone.Core.RootFolders;

namespace Chaptarr.Core.Test.MediaFiles
{
    public partial class ImportApprovedBooksAdditionalCopyFixture
    {
        [TestCase(0, false)]
        [TestCase(0, true)]
        [TestCase(2, false)]
        [TestCase(2, true)]
        public void queue_retry_recovers_the_swap_before_the_first_scan(int originalCount, bool sameNames)
        {
            var outcome = RunDuplicateImportScenario(Quality.MP3, Quality.M4B, fileCount: 2,
                existingFileCount: originalCount, retryInterrupted: true, sameUpgradeNames: sameNames);

            Assert.That(outcome.Results.Select(result => result.Result), Is.All.EqualTo(ImportResultType.Imported),
                string.Join(System.Environment.NewLine, outcome.Results.SelectMany(result => result.Errors)));
            Assert.That(outcome.TransferCalls, Is.EqualTo(2), "Retry must transfer the download, not adopt an interrupted swap.");
            Assert.That(outcome.MediaFileService.FilesByBook, Has.Count.EqualTo(2));
        }

        private static IRootFolderService ExampleImportRoot(string path, bool calibre = false)
        {
            var roots = new Mock<IRootFolderService>();
            var root = new RootFolder { Path = path, IsCalibreLibrary = calibre, CalibreSettings = calibre ? new CalibreSettings() : null };
            roots.Setup(service => service.All()).Returns(new List<RootFolder> { root });
            roots.Setup(service => service.GetBestRootFolder(It.IsAny<string>())).Returns(root);
            return roots.Object;
        }

        [TestCase(true)]
        [TestCase(false)]
        public void calibre_adds_a_free_format_and_preserves_existing_formats(bool sameFormat)
        {
            var outcome = RunDuplicateImportScenario(Quality.EPUB, sameFormat ? Quality.EPUB : Quality.MOBI,
                isManualImport: true, calibreUpgrade: true);

            Assert.That(outcome.Results.Single().Result, Is.EqualTo(sameFormat ? ImportResultType.Skipped : ImportResultType.Imported));
            Assert.That(outcome.ExistingFilesOnDisk, Is.True);
            Assert.That(outcome.RecycleBin.DeletedFiles, Is.Empty);
            Assert.That(outcome.MediaFileService.FilesByBook, Has.Count.EqualTo(sameFormat ? 1 : 2));
        }

        private static ICalibreProxy ExampleCalibre(string destination)
        {
            var calibre = new Mock<ICalibreProxy>();
            calibre.Setup(proxy => proxy.AddAndConvert(It.IsAny<BookFile>(), It.IsAny<CalibreSettings>()))
                .Returns((BookFile file, CalibreSettings _) =>
                {
                    Assert.That(file.CalibreId, Is.EqualTo(83));
                    File.Copy(file.Path, destination);
                    file.Path = destination;
                    return file;
                });
            return calibre.Object;
        }

        private static void LeavePendingUpgrade(string library, StubMediaFileService media, List<string> originals,
            List<string> sources, StubMoveBookFiles mover)
        {
            var incoming = sources.Select(source => UpgradeJournal.IncomingFile.Create(source,
                mover.DestinationsBySource[source], removeSource: true)).ToArray();
            var old = originals.Select(path => UpgradeJournal.OldFile.Create(path, "") with
            {
                Tracked = UpgradeJournal.TrackedFile.From(media.GetFileWithPath(path))
            }).ToArray();
            using var journal = UpgradeJournal.Prepare(incoming, old);
            foreach (var file in incoming)
            {
                File.Copy(file.Source, file.Temporary);
            }

            journal.Seal();
            journal.Swap();
        }

        private static void AssertRetryScan(string library, StubMediaFileService media)
        {
            var disk = new Mock<IDiskProvider>();
            disk.Setup(provider => provider.GetFiles(library, false)).Returns(() => Directory.EnumerateFiles(library));
            disk.Setup(provider => provider.GetDirectories(library)).Returns(() => Directory.EnumerateDirectories(library));
            var unreadable = new HashSet<string>();
            var files = new UpgradeScanWalker(disk.Object, null, null, LogManager.GetCurrentClassLogger())
                .Enumerate(library, library, unreadable).ToList();
            Assert.That(unreadable, Is.Empty);
            Assert.That(files.Any(UpgradeJournal.IsJournal), Is.False);
            Assert.That(media.FilesByBook.Select(file => File.ReadAllText(file.Path)), Is.All.EqualTo("incoming"));
        }
    }
}
