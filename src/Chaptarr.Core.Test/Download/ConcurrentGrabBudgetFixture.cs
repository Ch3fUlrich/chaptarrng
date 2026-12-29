using System;
using System.Reflection;
using System.Collections.Generic;
using System.Linq;
using System.IO;
using System.Threading.Tasks;
using Moq;
using NLog;
using NUnit.Framework;
using NzbDrone.Core.Books;
using NzbDrone.Core.Configuration;
using NzbDrone.Core.Download;
using NzbDrone.Core.Download.GrabBudget;
using NzbDrone.Core.Qualities;
using NzbDrone.Core.Lifecycle;
using NzbDrone.Core.Queue;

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
            public Exception DeleteError { get; set; }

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
                    case "Update":
                        var updated = (GrabBudgetLog)args[0];
                        Store[Store.FindIndex(row => row.Id == updated.Id)] = updated;
                        return updated;
                    case "DeleteUnfinished":
                        Store.RemoveAll(row => row.ReservationStartedAt != null);
                        return null;
                    case "Delete":
                        if (DeleteError != null)
                        {
                            throw DeleteError;
                        }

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


        [Test]
        public async Task parallel_decisions_reserve_the_queue_slot()
        {
            var repo = InMemoryGrabBudgetLogRepository.Create();
            var config = GrabBudgetConfigProxy.Create(enabled: true, maxPerRun: 5, maxPerDay: 5, maxActiveQueue: 1);
            var gate = new GatedDownloadService();
            var subject = BuildSubject(repo, config, Now, out _, out _, downloadService: gate);
            var first = subject.ProcessDecisions(BuildDecisions(1, BookMediaType.Audiobook, Quality.M4B, startId: 45000));
            await gate.FirstCallStarted.Task;
            try
            {
                var second = await subject.ProcessDecisions(BuildDecisions(1, BookMediaType.Audiobook, Quality.M4B, startId: 45001));

                Assert.That(second.Grabbed, Is.Empty);
                Assert.That(second.Budget.StopReason, Is.EqualTo(GrabBudgetStopReason.MaxActiveQueueReached));
            }
            finally
            {
                gate.Release.TrySetResult(true);
                await first;
            }
        }
        [Test]
        public void completed_grabs_stop_reserving_queue_space_if_polls_never_succeed()
        {
            var now = Now;
            var clock = new Mock<IGrabBudgetClock>();
            clock.SetupGet(value => value.UtcNow).Returns(() => now);
            var repo = InMemoryGrabBudgetLogRepository.Create();
            var config = GrabBudgetConfigProxy.Create(enabled: true, maxPerDay: 5, maxActiveQueue: 1);
            var service = new GrabBudgetService((IGrabBudgetLogRepository)repo, config, clock.Object,
                LogManager.GetCurrentClassLogger(), queueService: Mock.Of<IQueueService>());

            service.ReserveGrab(0, 0).Reservation.Complete();
            Assert.That(service.ReserveGrab(0, 0).Budget.StopReason, Is.EqualTo(GrabBudgetStopReason.MaxActiveQueueReached));

            now = now.AddMinutes(5);
            using var slot = service.ReserveGrab(0, 0).Reservation;
            Assert.That(slot, Is.Not.Null);
            Assert.That(service.GrabsInLastDay(now), Is.EqualTo(2));
        }

        [Test]
        public void startup_releases_only_unfinished_reservations()
        {
            var repo = InMemoryGrabBudgetLogRepository.Create();
            var config = GrabBudgetConfigProxy.Create(enabled: true);
            var service = NewBudgetService(repo, config);
            var (_, finished) = service.ReserveGrab(0, 0);
            finished.Complete();
            var (_, interrupted) = service.ReserveGrab(0, 0);
            Assert.That(interrupted.StartedAt, Is.EqualTo(Now));

            ((GrabBudgetService)NewBudgetService(repo, config)).Handle(new ApplicationStartedEvent());

            Assert.That(repo.Store, Has.Count.EqualTo(1));
            Assert.That(repo.Store.Single().ReservationStartedAt, Is.Null);
        }

        [Test]
        public void rollback_database_error_preserves_the_first_failure()
        {
            var repo = InMemoryGrabBudgetLogRepository.Create();
            var service = NewBudgetService(repo, GrabBudgetConfigProxy.Create(enabled: true));
            var first = new IOException("example grab failure");
            repo.DeleteError = new InvalidOperationException("example busy database");

            var failure = Assert.Throws<IOException>(() =>
            {
                using var slot = service.ReserveGrab(0, 0).Reservation;
                throw first;
            });

            Assert.That(failure, Is.SameAs(first));
        }
    }
}
