using System.Collections.Generic;
using System.Threading.Tasks;
using Moq;
using NLog;
using NUnit.Framework;
using NzbDrone.Core.Books;
using NzbDrone.Core.Configuration;
using NzbDrone.Core.DecisionEngine;
using NzbDrone.Core.Download;
using NzbDrone.Core.MediaFiles;
using NzbDrone.Core.Parser.Model;
using NzbDrone.Core.Qualities;

namespace Chaptarr.Core.Test.Download
{
    public partial class ProcessDownloadDecisionsFixture
    {
        [TestCase(ReleaseSourceType.Rss, false, true, 0)]
        [TestCase(ReleaseSourceType.Search, false, true, 0)]
        [TestCase(ReleaseSourceType.Search, false, false, 1)]
        [TestCase(ReleaseSourceType.Rss, true, true, 1)]
        public async Task automatic_grabs_respect_existing_files_of_the_release_media_type(ReleaseSourceType source, bool allow, bool sameFormat, int grabs)
        {
            var downloadService = new RecordingDownloadService();
            var config = new Mock<IConfigService>();
            config.SetupGet(service => service.AllowReplacingAndMovingLibraryFiles).Returns(allow);
            var subject = new ProcessDownloadDecisions(downloadService, new IdentityPrioritizer(),
                new NoopPendingReleaseService(), config.Object, null, LogManager.GetCurrentClassLogger());
            var book = new Book
            {
                Id = 12,
                MediaType = BookMediaType.Audiobook,
                BookFiles = new List<BookFile> { new() { Quality = new QualityModel(sameFormat ? Quality.MP3 : Quality.EPUB) } }
            };
            var decision = BuildDecision(book, "Example Release", Quality.M4B);
            decision.RemoteBook.ReleaseSource = source;

            if (source == ReleaseSourceType.Rss)
            {
                await subject.ProcessDecisions(new List<DownloadDecision> { decision });
            }
            else
            {
                await subject.ProcessCommandDecisions(new List<DownloadDecision> { decision }, new ScheduledGrabBudget(0, 0, 0));
            }

            Assert.That(downloadService.Downloaded, Has.Count.EqualTo(grabs));
        }
    }
}
