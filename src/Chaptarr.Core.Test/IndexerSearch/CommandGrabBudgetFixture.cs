using System.Collections.Generic;
using Moq;
using NLog;
using NUnit.Framework;
using NzbDrone.Core.DecisionEngine;
using NzbDrone.Core.Download;
using NzbDrone.Core.Download.GrabBudget;
using NzbDrone.Core.IndexerSearch;
using NzbDrone.Core.Messaging.Commands;

namespace Chaptarr.Core.Test.IndexerSearch
{
    public partial class ScheduledMissingSearchFixture
    {
        [Test]
        public void manual_missing_search_carries_the_grab_count_across_authors()
        {
            var counts = new List<int>();
            var processor = new Mock<IProcessDownloadDecisions>();
            processor.Setup(p => p.ProcessCommandDecisions(It.IsAny<List<DownloadDecision>>(), It.IsAny<ScheduledGrabBudget>()))
                .ReturnsAsync((List<DownloadDecision> _, ScheduledGrabBudget run) =>
                {
                    counts.Add(run.Grabbed);
                    return run.Grabbed < 2
                        ? new ProcessedDecisions(new() { new DownloadDecision(null) }, new(), new())
                        : new ProcessedDecisions(new(), new(), new())
                        {
                            Budget = GrabBudgetResult.Block(GrabBudgetStopReason.MaxPerRunReached, "limit")
                        };
                });
            var service = new BookSearchService(_search.Object, _books.Object, null, _queue.Object, processor.Object,
                LogManager.GetCurrentClassLogger());

            service.Execute(new MissingBookSearchCommand { Trigger = CommandTrigger.Manual });

            Assert.That(counts, Is.EqualTo(new[] { 0, 1, 2 }));
            Assert.That(_searched, Is.EqualTo(new[] { 1, 2, 3 }));
        }
    }
}
