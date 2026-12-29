using System.Linq;
using NUnit.Framework;
using NzbDrone.Core.MediaFiles.BookImport;
using NzbDrone.Core.Qualities;

namespace Chaptarr.Core.Test.MediaFiles
{
    public partial class ImportApprovedBooksAdditionalCopyFixture
    {
        [Test]
        public void opting_in_still_stages_and_commits_the_whole_replacement()
        {
            var outcome = RunDuplicateImportScenario(Quality.MP3, Quality.M4B, fileCount: 2, allowLibraryChanges: true);

            Assert.That(outcome.Results.Select(result => result.Result), Is.All.EqualTo(ImportResultType.Imported));
            Assert.That(outcome.StagedFiles, Is.EqualTo(2));
            Assert.That(outcome.MediaFileService.ReplaceCalls, Is.EqualTo(1));
            Assert.That(outcome.RecycleBin.DeletedFiles, Has.Count.EqualTo(2));
        }
    }
}
