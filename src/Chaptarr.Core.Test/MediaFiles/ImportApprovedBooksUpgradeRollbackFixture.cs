using System.IO;
using System.Linq;
using NUnit.Framework;
using NzbDrone.Core.MediaFiles;
using NzbDrone.Core.MediaFiles.BookImport;
using NzbDrone.Core.Qualities;

namespace Chaptarr.Core.Test.MediaFiles
{
    public partial class ImportApprovedBooksAdditionalCopyFixture
    {
        private static void BlockUpgradeTestDestination(bool block, string destination)
        {
            if (block)
            {
                Directory.CreateDirectory(destination);
            }
        }

        [TestCase(false, false)]
        [TestCase(true, false)]
        [TestCase(true, true)]
        public void disabled_import_refuses_replacement_or_relocation_before_any_transfer(bool manual, bool relocate)
        {
            var outcome = RunDuplicateImportScenario(Quality.MP3, relocate ? Quality.MP3 : Quality.M4B,
                isManualImport: manual, relocateTracked: relocate, replaceExisting: !relocate, allowLibraryChanges: false);

            Assert.That(outcome.Results.Single().Errors, Does.Contain(LibraryFileChanges.DisabledMessage));
            Assert.That(outcome.TransferCalls, Is.Zero);
            Assert.That(outcome.ExistingFilesOnDisk && outcome.SourceFilesOnDisk, Is.True);
            Assert.That(outcome.MediaFileService.ReplaceCalls, Is.Zero);
            Assert.That(outcome.RecycleBin.DeletedFiles, Is.Empty);
        }

        [Test]
        public void upgrade_checks_the_combined_size_before_staging_the_first_part()
        {
            var outcome = RunDuplicateImportScenario(Quality.MP3, Quality.M4B, fileCount: 2,
                batchFreeSpace: 100L * 1024 * 1024 + 12);

            Assert.That(outcome.TransferCalls, Is.Zero);
            Assert.That(outcome.Results.Select(result => result.Result), Is.All.EqualTo(ImportResultType.Skipped));
            Assert.That(outcome.ExistingFilesOnDisk, Is.True);
        }

        [Test]
        public void failed_copy_commit_cleans_up_the_new_book_instance()
        {
            RunDuplicateImportScenario(Quality.MP3, Quality.M4B, fileCount: 2, upgradeAllowed: false, failCopyCommit: true);
        }

        [TestCase(false)]
        [TestCase(true)]
        public void named_manual_import_moves_tracked_parts_only_to_free_destinations(bool occupied)
        {
            var outcome = RunDuplicateImportScenario(Quality.M4B, Quality.M4B, fileCount: 2,
                isManualImport: true, relocateTracked: true, blockSecondDestination: occupied);

            Assert.That(outcome.Results.Select(result => result.Result),
                Is.All.EqualTo(occupied ? ImportResultType.Skipped : ImportResultType.Imported));
            Assert.That(outcome.ExistingFilesOnDisk, Is.EqualTo(occupied));
            Assert.That(outcome.MediaFileService.FilesByBook.Select(file => file.Id), Is.EquivalentTo(new[] { 9001, 9002 }));
            Assert.That(outcome.RecycleBin.DeletedFiles, Is.Empty);
        }

        [TestCase("rejected-unmatched")]
        [TestCase("rejected")]
        public void an_incomplete_new_book_can_import_without_converting_its_approved_parts(string extra)
        {
            var outcome = RunDuplicateImportScenario(Quality.MP3, Quality.MP3, fileCount: 3,
                existingFileCount: 0, incompletePart: extra, convertNewBook: true);

            Assert.That(outcome.Results.Count(result => result.Result == ImportResultType.Imported), Is.EqualTo(2));
            Assert.That(outcome.MediaFileService.FilesByBook.Select(file => file.Quality.Quality), Is.All.EqualTo(Quality.MP3));
        }

        [TestCase(0, "unmatched", 2)]
        [TestCase(0, "rejected", 2)]
        [TestCase(0, "image", 2)]
        [TestCase(3, "image", 2)]
        public void a_new_book_or_a_replacement_with_an_unmatched_cover_can_import(int existing, string extra, int imported)
        {
            var outcome = RunDuplicateImportScenario(Quality.MP3, Quality.M4B, fileCount: 3,
                existingFileCount: existing, incompletePart: extra);

            Assert.That(outcome.Results.Count(result => result.Result == ImportResultType.Imported), Is.EqualTo(imported));
            Assert.That(outcome.TransferCalls, Is.EqualTo(imported));
        }

        [Test]
        public void replacing_one_part_never_recycles_a_part_kept_by_the_batch()
        {
            var outcome = RunDuplicateImportScenario(Quality.M4B, Quality.M4B, fileCount: 2,
                existingFileCount: 1, isManualImport: true, keepFirstPart: true);

            Assert.That(outcome.Results.Select(result => result.Result), Is.All.EqualTo(ImportResultType.Imported));
            Assert.That(outcome.ExistingFilesOnDisk, Is.True);
            Assert.That(outcome.RecycleBin.DeletedFiles, Is.Empty);
            Assert.That(outcome.MediaFileService.FilesByBook, Has.Count.EqualTo(2));
        }

        [Test]
        public void failed_second_transfer_restores_every_old_part_without_recycling()
        {
            var outcome = RunDuplicateImportScenario(Quality.MP3, Quality.M4B, fileCount: 2, blockSecondDestination: true);

            Assert.Multiple(() =>
            {
                Assert.That(outcome.TransferCalls, Is.Zero);
                Assert.That(outcome.Results.Count, Is.EqualTo(2));
                Assert.That(outcome.Results.All(result => result.Result != ImportResultType.Imported), Is.True);
                Assert.That(outcome.ExistingFilesOnDisk, Is.True);
                Assert.That(outcome.SourceFilesOnDisk, Is.True);
                Assert.That(outcome.MediaFileService.FilesByBook.Select(file => file.Quality.Quality), Is.EqualTo(new[] { Quality.MP3, Quality.MP3 }));
                Assert.That(outcome.MediaFileService.ReplaceCalls, Is.Zero);
                Assert.That(outcome.RecycleBin.DeletedFiles, Is.Empty);
            });
        }

        [Test]
        public void failed_first_transfer_does_not_import_the_second_part_beside_the_old_book()
        {
            var outcome = RunDuplicateImportScenario(Quality.MP3, Quality.M4B, fileCount: 2, blockFirstDestination: true);

            Assert.Multiple(() =>
            {
                Assert.That(outcome.Results.All(result => result.Result != ImportResultType.Imported), Is.True);
                Assert.That(outcome.SourceFilesOnDisk, Is.True);
                Assert.That(outcome.ExistingFilesOnDisk, Is.True);
                Assert.That(outcome.MediaFileService.ReplaceCalls, Is.Zero);
                Assert.That(outcome.RecycleBin.DeletedFiles, Is.Empty);
            });
        }
        [TestCase("unmatched")]
        [TestCase("rejected")]
        public void a_bad_part_prevents_any_transfer_for_a_replacement(string incompletePart)
        {
            var outcome = RunDuplicateImportScenario(Quality.MP3, Quality.M4B, fileCount: 2, incompletePart: incompletePart);

            Assert.That(outcome.Results.All(result => result.Result != ImportResultType.Imported), Is.True);
            Assert.That(outcome.TransferCalls, Is.Zero);
            Assert.That(outcome.SourceFilesOnDisk && outcome.ExistingFilesOnDisk, Is.True);
            Assert.That(outcome.MediaFileService.ReplaceCalls, Is.Zero);
        }

        [TestCase(1)]
        [TestCase(2)]
        public void a_truncated_temporary_transfer_never_displaces_the_old_book(int failedPart)
        {
            var outcome = RunDuplicateImportScenario(Quality.MP3, Quality.M4B, fileCount: 2, failUpgradeTransferAt: failedPart);

            Assert.That(outcome.Results.All(result => result.Result != ImportResultType.Imported), Is.True);
            Assert.That(outcome.TransferCalls, Is.EqualTo(failedPart));
            Assert.That(outcome.SourceFilesOnDisk && outcome.ExistingFilesOnDisk, Is.True);
            Assert.That(outcome.MediaFileService.ReplaceCalls, Is.Zero);
        }
        [TestCase(0, ImportResultType.Imported, "incoming")]
        [TestCase(2, ImportResultType.Skipped, "existing")]
        public void managed_replica_is_replaced_only_with_the_primary_file(int failure, ImportResultType result, string expectedReplica)
        {
            var outcome = RunDuplicateImportScenario(Quality.EPUB, Quality.EPUB, isManualImport: true,
                withReplica: true, failUpgradeTransferAt: failure);

            Assert.That(outcome.Results.Single().Result, Is.EqualTo(result));
            Assert.That(outcome.ReplicaContent, Is.EqualTo(expectedReplica));
            Assert.That(outcome.DestinationContent, Is.EqualTo(failure == 0 ? "incoming" : null));
            Assert.That(outcome.SourceFilesOnDisk, Is.True);
        }
    }
}
