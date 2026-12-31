using System;
using System.Threading;
using Moq;
using NLog;
using NUnit.Framework;
using NzbDrone.Common;
using NzbDrone.Common.Messaging;
using NzbDrone.Core.Messaging.Events;

namespace Chaptarr.Core.Test.Messaging
{
    [TestFixture]
    [NonParallelizable]
    public class EventAggregatorDispatchFixture
    {
        private sealed class Outer : IEvent
        {
        }

        private sealed class Inner : IEvent
        {
        }

        [Test]
        public void should_dispatch_nested_bursts_when_all_slots_are_occupied()
        {
            const int slots = 32;
            const int nestedPublishesPerHandler = 256;
            var timeout = TimeSpan.FromSeconds(15);
            using var outerHandlersStarted = new CountdownEvent(slots);
            using var allowNestedPublish = new ManualResetEventSlim();
            using var innerHandlersCompleted = new CountdownEvent(slots * nestedPublishesPerHandler);

            var factory = new Mock<IServiceFactory>();
            var handler = new Mock<IHandleAsync<IEvent>>();
            factory.Setup(f => f.BuildAll<IHandleAsync<IEvent>>()).Returns(new[] { handler.Object });

            var bus = new EventAggregator(LogManager.GetLogger(nameof(EventAggregatorDispatchFixture)), factory.Object);
            handler.Setup(h => h.HandleAsync(It.IsAny<IEvent>())).Callback<IEvent>(message =>
            {
                if (message is Outer)
                {
                    outerHandlersStarted.Signal();
                    allowNestedPublish.Wait();
                    for (var i = 0; i < nestedPublishesPerHandler; i++)
                    {
                        bus.PublishEvent(new Inner());
                    }
                }
                else if (message is Inner)
                {
                    innerHandlersCompleted.Signal();
                }
            });

            ThreadPool.GetMinThreads(out var workers, out var io);
            try
            {
                Assert.That(ThreadPool.SetMinThreads(Math.Max(workers, slots * 2), io), Is.True);
                for (var i = 0; i < slots; i++)
                {
                    bus.PublishEvent(new Outer());
                }

                Assert.That(outerHandlersStarted.Wait(timeout), Is.True, "Outer handlers did not occupy all dispatch slots");
                allowNestedPublish.Set();
                Assert.That(innerHandlersCompleted.Wait(timeout), Is.True, "Nested dispatch stalled during a burst");
                bus.StopAsyncDispatch();
                handler.Verify(h => h.HandleAsync(It.IsAny<Inner>()), Times.Exactly(slots * nestedPublishesPerHandler));
            }
            finally
            {
                allowNestedPublish.Set();
                ThreadPool.SetMinThreads(workers, io);
            }
        }
    }
}
