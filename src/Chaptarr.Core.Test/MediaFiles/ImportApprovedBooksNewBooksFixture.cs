using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Threading;
using Moq;
using NzbDrone.Core.RootFolders;
using NUnit.Framework;
using NzbDrone.Core.DecisionEngine;
using NzbDrone.Core.Download;
using NzbDrone.Core.MediaFiles.BookImport;
using NzbDrone.Core.Parser.Model;
using NzbDrone.Core.Qualities;

namespace Chaptarr.Core.Test.MediaFiles
{
    public partial class ImportApprovedBooksAdditionalCopyFixture
    {
        private static List<ImportResult> ImportWithOptionalRestart(ImportApprovedBooks service, Func<ImportApprovedBooks> createImporter,
            List<ImportDecision<LocalBook>> decisions, bool replaceExisting, bool downloadForced, ImportMode mode, bool restartNew,
            StubMediaFileService mediaFileService, List<string> sourcePaths, bool retagFirstPart = false)
        {
            using var interrupted = new CancellationTokenSource();
            if (restartNew)
            {
                mediaFileService.AfterAdd = () =>
                {
                    if (retagFirstPart)
                    {
                        var row = mediaFileService.FilesByBook.Single();
                        File.AppendAllText(row.Path, "synthetic tags");
                        row.Size = new FileInfo(row.Path).Length;
                        row.Modified = File.GetLastWriteTimeUtc(row.Path);
                    }

                    interrupted.Cancel();
                };
            }

            var results = service.Import(
                decisions,
                replaceExisting: replaceExisting,
                downloadClientItem: new DownloadClientItem { DownloadId = "duplicate-copy", DownloadForced = downloadForced },
                importMode: mode,
                cancellationToken: interrupted.Token);

            if (restartNew)
            {
                Assert.That(results.Count(result => result.Result == ImportResultType.Imported), Is.EqualTo(1));
                Assert.That(mediaFileService.FilesByBook, Has.Count.EqualTo(1));
                Assert.That(sourcePaths.All(File.Exists), Is.True);
                mediaFileService.AfterAdd = null;
                results = createImporter().Import(decisions, replaceExisting, importMode: mode);
                Assert.That(mediaFileService.FilesByBook.Select(file => file.Part), Is.EquivalentTo(new[] { 1, 2 }));
            }

            return results;
        }

        [Test]
        public void off_keeps_existing_shelf_parts_without_calling_the_merger()
        {
            var root = Directory.CreateTempSubdirectory("synthetic-shelf-").FullName;
            try
            {
                var source = Directory.CreateDirectory(Path.Combine(root, "unfiled")).FullName;
                var target = Directory.CreateDirectory(Path.Combine(root, "target")).FullName;
                var (profile, author, book, edition) = CreateAudiobookConversionGraph(39);
                profile.MergeMultiPartFiles = true;
                var decisions = MultiPartDecisions(source, author, book, edition, 2);
                var converter = new SuccessfulM4bConversionService();
                var roots = new Mock<IRootFolderService>();
                roots.Setup(service => service.GetBestRootFolder(It.IsAny<string>())).Returns(new RootFolder { Path = root });
                var subject = CreateServiceForPartNaming(edition, converter, target, transferFilesOnDisk: true,
                    diskProvider: CreateDiskProviderProxy(), rootFolderService: roots.Object);

                subject.Import(decisions, replaceExisting: false, importMode: ImportMode.Move);

                Assert.That(converter.ConvertCalls, Is.Zero);
                Assert.That(Directory.GetFiles(source, "*.mp3"), Has.Length.EqualTo(2));
            }
            finally
            {
                Directory.Delete(root, recursive: true);
            }
        }

        [TestCase(false)]
        [TestCase(true)]
        public void missing_row_on_a_mounted_shelf_does_not_block_an_import(bool sameDestination)
        {
            var outcome = RunDuplicateImportScenario(Quality.MP3, Quality.MP3, missingRow: true, existingAtDestination: sameDestination, allowLibraryChanges: false);
            Assert.That(outcome.Results.Single().Result, Is.EqualTo(ImportResultType.Imported));
            Assert.That(outcome.DestinationContent, Is.EqualTo("incoming"));
        }

        [TestCase(ImportMode.Copy)]
        [TestCase(ImportMode.Move)]
        public void new_multipart_book_uses_no_upgrade_journal_with_replacement_enabled(ImportMode mode)
        {
            var outcome = RunDuplicateImportScenario(Quality.MP3, Quality.MP3, fileCount: 2, existingFileCount: 0,
                allowLibraryChanges: true, mode: mode);

            Assert.That(outcome.Results.Select(result => result.Result), Is.All.EqualTo(ImportResultType.Imported));
            Assert.That(outcome.StagedFiles, Is.Zero);
            Assert.That(outcome.SourceFilesOnDisk, Is.EqualTo(mode == ImportMode.Copy));
        }

        [Test]
        public void retry_recognizes_the_committed_part_after_the_library_tags_change()
        {
            var outcome = RunDuplicateImportScenario(Quality.MP3, Quality.MP3, fileCount: 2, existingFileCount: 0,
                restartNew: true, allowLibraryChanges: false, mode: ImportMode.Copy, retagFirstPart: true);
            Assert.That(outcome.Results.Select(result => result.Result), Is.All.EqualTo(ImportResultType.Imported));
            Assert.That(outcome.TransferCalls, Is.EqualTo(2));
        }

        [Test]
        public void new_book_keeps_the_first_part_and_download_when_second_transfer_fails()
        {
            var outcome = RunDuplicateImportScenario(Quality.MP3, Quality.MP3, fileCount: 2, existingFileCount: 0,
                blockSecondDestination: true, allowLibraryChanges: false, mode: ImportMode.Move);

            Assert.That(outcome.Results.Select(result => result.Result), Is.EqualTo(new[] { ImportResultType.Imported, ImportResultType.Skipped }));
            Assert.That(outcome.MediaFileService.FilesByBook, Has.Count.EqualTo(1));
            Assert.That(outcome.StagedFiles, Is.Zero);
            Assert.That(outcome.SourceFilesOnDisk, Is.True);
        }

        [Test]
        public void new_book_retry_after_restart_skips_the_committed_part()
        {
            var outcome = RunDuplicateImportScenario(Quality.MP3, Quality.MP3, fileCount: 2, existingFileCount: 0,
                restartNew: true, allowLibraryChanges: false, mode: ImportMode.Move);

            Assert.That(outcome.Results.Select(result => result.Result), Is.All.EqualTo(ImportResultType.Imported));
            Assert.That(outcome.TransferCalls, Is.EqualTo(2));
            Assert.That(outcome.StagedFiles, Is.Zero);
            Assert.That(outcome.SourceFilesOnDisk, Is.False);
        }

        [Test]
        public void compatibility_retry_keeps_all_part_numbers_even_when_committed_part_has_the_same_size()
        {
            var outcome = RunDuplicateImportScenario(Quality.MP3, Quality.MP3, fileCount: 2, existingFileCount: 0,
                bookshelfMatchCompatibility: true, restartNew: true, allowLibraryChanges: false, mode: ImportMode.Move);

            Assert.That(outcome.Results.Select(result => result.Result), Is.All.EqualTo(ImportResultType.Imported));
            Assert.That(outcome.MediaFileService.FilesByBook.OrderBy(file => file.Part).Select(file => (file.Part, file.PartCount)),
                Is.EqualTo(new[] { (1, 2), (2, 2) }));
            Assert.That(outcome.TransferCalls, Is.EqualTo(2));
        }

        [Test]
        public void new_book_leaves_an_untracked_destination_untouched_even_with_adoption_enabled()
        {
            var outcome = RunDuplicateImportScenario(Quality.MP3, Quality.MP3, existingUntracked: true, existingAtDestination: true,
                keepExistingLibraryFileOnImportConflict: true, allowLibraryChanges: false);

            Assert.That(outcome.Results.Single().Result, Is.EqualTo(ImportResultType.Skipped));
            Assert.That(outcome.DestinationContent, Is.EqualTo("existing"));
            Assert.That(outcome.MediaFileService.FilesByBook, Is.Empty);
            Assert.That(outcome.SourceFilesOnDisk, Is.True);
        }
    }
}
