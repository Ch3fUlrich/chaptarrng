using System;
using System.Reflection;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;
using Moq;
using NLog;
using NUnit.Framework;
using NzbDrone.Core.Books;
using NzbDrone.Core.Configuration;
using NzbDrone.Core.Download;
using NzbDrone.Core.Download.GrabBudget;
using NzbDrone.Core.Qualities;

namespace Chaptarr.Core.Test.Download
{
    public partial class GrabBudgetFixture
    {
        [TestCase(false)]
        [TestCase(true)]
        public async Task parallel_decisions_reserve_the_daily_slot_and_the_book(bool sameBook)
        {
            var repo = InMemoryGrabBudgetLogRepository.Create();
            var config = GrabBudgetConfigProxy.Create(enabled: true, maxPerRun: 5, maxPerDay: sameBook ? 5 : 1);
            var gate = new GatedDownloadService();
            var subject = BuildSubject(repo, config, Now, out _, out _, downloadService: gate);
            var first = subject.ProcessDecisions(BuildDecisions(1, BookMediaType.Audiobook, Quality.M4B, startId: 41000));
            await gate.FirstCallStarted.Task;
            try
            {
                var second = await subject.ProcessDecisions(BuildDecisions(1, BookMediaType.Audiobook, Quality.M4B,
                    startId: sameBook ? 41000 : 41001));

                Assert.That(second.Grabbed, Is.Empty);
                Assert.That(repo.Store, Has.Count.EqualTo(1));
            }
            finally
            {
                gate.Release.TrySetResult(true);
                await first;
            }

            Assert.That(repo.Store, Has.Count.EqualTo(1));
        }
        [Test]
        public async Task failed_grab_returns_the_slot_for_the_next_command()
        {
            var repo = InMemoryGrabBudgetLogRepository.Create();
            var config = GrabBudgetConfigProxy.Create(enabled: true, maxPerRun: 5, maxPerDay: 1);
            var downloads = new FailingDownloadService(failCount: 1);
            var subject = BuildSubject(repo, config, Now, out _, out _, downloadService: downloads);
            var decisions = BuildDecisions(1, BookMediaType.Audiobook, Quality.M4B, startId: 43000);

            Assert.That((await subject.ProcessDecisions(decisions)).Grabbed, Is.Empty);
            Assert.That(repo.Store, Is.Empty);
            Assert.That((await subject.ProcessDecisions(decisions)).Grabbed, Has.Count.EqualTo(1));
            Assert.That(repo.Store, Has.Count.EqualTo(1));
        }

        [Test]
        public async Task automatic_grab_holds_an_undecidable_shelf_before_using_budget()
        {
            var config = Mock.Of<IConfigService>(x => x.GrabBudgetEnabled &&
                x.AudiobookShelfRoutingMode == AudiobookShelfRoutingMode.Enforce);
            var routing = new AudiobookShelfRouting(Array.Empty<NzbDrone.Core.RootFolders.RootFolder>(), null, null, null, null);
            var router = Mock.Of<IAudiobookShelfRouter>(x => x.GetRouting() == routing);
            var downloads = new RecordingDownloadService();
            var repo = InMemoryGrabBudgetLogRepository.Create();
            var subject = new ProcessDownloadDecisions(downloads, new IdentityPrioritizer(), new NoopPendingReleaseService(),
                config, null, LogManager.GetCurrentClassLogger(), NewBudgetService(repo, config), shelfRouter: router);

            var result = await subject.ProcessDecisions(BuildDecisions(1, BookMediaType.Audiobook, Quality.M4B, startId: 44000));

            Assert.That(result.Grabbed, Is.Empty);
            Assert.That(downloads.Downloaded, Is.Empty);
            Assert.That(repo.Store, Is.Empty);
        }

        public class InMemoryGrabBudgetLogRepository : DispatchProxy
        {
            public List<GrabBudgetLog> Store { get; } = new();
            private int _nextId;

            protected override object Invoke(MethodInfo targetMethod, object[] args)
            {
                switch (targetMethod?.Name)
                {
                    case "Insert":
                        var model = (GrabBudgetLog)args[0];
                        model.Id = ++_nextId;
                        Store.Add(model);
                        return model;
                    case "Since":
                        var cutoff = (DateTime)args[0];
                        return Store.Where(r => r.GrabbedAt >= cutoff).ToList();
                    case "DeleteBefore":
                        var before = (DateTime)args[0];
                        Store.RemoveAll(r => r.GrabbedAt < before);
                        return null;
                    case "Delete":
                        Store.RemoveAll(row => row.Id == (int)args[0]);
                        return null;
                    case "All":
                        return Store.ToList();
                    default: throw new NotImplementedException($"Test repository does not implement {targetMethod?.Name}");
                }
            }

            public static InMemoryGrabBudgetLogRepository Create()
            {
                // Returns the proxy as its concrete stub type so tests can inspect Store.
                return (InMemoryGrabBudgetLogRepository)DispatchProxy.Create<IGrabBudgetLogRepository, InMemoryGrabBudgetLogRepository>();
            }
        }

    }
}
