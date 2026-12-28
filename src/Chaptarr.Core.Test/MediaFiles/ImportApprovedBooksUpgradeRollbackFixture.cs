using System.IO;
using System.Linq;
using NUnit.Framework;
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

        [Test]
        public void failed_second_transfer_restores_every_old_part_without_recycling()
        {
            var outcome = RunDuplicateImportScenario(Quality.MP3, Quality.M4B, fileCount: 2, blockSecondDestination: true);

            Assert.Multiple(() =>
            {
                Assert.That(outcome.TransferCalls, Is.EqualTo(2));
                Assert.That(outcome.Results.Count, Is.EqualTo(2));
                Assert.That(outcome.Results.All(result => result.Result != ImportResultType.Imported), Is.True);
                Assert.That(outcome.ExistingFilesOnDisk, Is.True);
                Assert.That(outcome.SourceFilesOnDisk, Is.True);
                Assert.That(outcome.MediaFileService.FilesByBook.Select(file => file.Quality.Quality), Is.EqualTo(new[] { Quality.MP3, Quality.MP3 }));
                Assert.That(outcome.MediaFileService.ReplaceCalls, Is.Zero);
                Assert.That(outcome.RecycleBin.DeletedFiles, Is.Empty);
            });
        }
    }
}
