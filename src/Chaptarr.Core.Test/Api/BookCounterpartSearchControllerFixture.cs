using System.Collections.Generic;
using System.Linq;
using Chaptarr.Api.V1.Books;
using Microsoft.AspNetCore.Mvc;
using Moq;
using NUnit.Framework;
using NzbDrone.Core.Books;
using NzbDrone.Core.IndexerSearch;
using NzbDrone.Core.Messaging.Commands;

namespace Chaptarr.Core.Test.Api
{
    [TestFixture]
    public class BookCounterpartSearchControllerFixture
    {
        [Test]
        public void should_queue_one_normal_search_for_resolved_counterparts()
        {
            var searchService = new Mock<IBookCounterpartSearchService>();
            searchService.Setup(service => service.Resolve(It.Is<IEnumerable<int>>(ids => ids.SequenceEqual(new[] { 1, 2 }))))
                .Returns(new BookCounterpartSearchResult { BookIds = new List<int> { 11, 12 }, SkippedBookCount = 1 });
            var commandQueue = new Mock<IManageCommandQueue>();
            commandQueue.Setup(queue => queue.Push(
                    It.IsAny<BookSearchCommand>(),
                    It.IsAny<CommandPriority>(),
                    It.IsAny<CommandTrigger>()))
                .Returns(new CommandModel { Id = 51 });

            var action = new BookCounterpartSearchController(searchService.Object, commandQueue.Object)
                .SearchOtherFormat(new BookCounterpartSearchRequest { BookIds = new List<int> { 1, 2, 2, 0 } });

            var objectResult = (ObjectResult)action.Result;
            var response = (BookCounterpartSearchResponse)objectResult.Value;
            Assert.That(objectResult.StatusCode, Is.EqualTo(202));
            Assert.That(response.CommandId, Is.EqualTo(51));
            Assert.That(response.QueuedBookCount, Is.EqualTo(2));
            Assert.That(response.SkippedBookCount, Is.EqualTo(1));
            commandQueue.Verify(queue => queue.Push(
                It.Is<BookSearchCommand>(command => command.BookIds.SequenceEqual(new[] { 11, 12 })),
                CommandPriority.Normal,
                CommandTrigger.Manual), Times.Once);
        }

        [Test]
        public void should_report_skips_without_queueing_an_empty_search()
        {
            var searchService = new Mock<IBookCounterpartSearchService>();
            searchService.Setup(service => service.Resolve(It.IsAny<IEnumerable<int>>()))
                .Returns(new BookCounterpartSearchResult { SkippedBookCount = 3 });
            var commandQueue = new Mock<IManageCommandQueue>();

            var action = new BookCounterpartSearchController(searchService.Object, commandQueue.Object)
                .SearchOtherFormat(new BookCounterpartSearchRequest { BookIds = new List<int> { 1, 2, 3 } });

            var response = (BookCounterpartSearchResponse)((ObjectResult)action.Result).Value;
            Assert.That(response.CommandId, Is.Null);
            Assert.That(response.QueuedBookCount, Is.Zero);
            Assert.That(response.SkippedBookCount, Is.EqualTo(3));
            commandQueue.Verify(queue => queue.Push(
                It.IsAny<BookSearchCommand>(),
                It.IsAny<CommandPriority>(),
                It.IsAny<CommandTrigger>()), Times.Never);
        }

        [Test]
        public void should_reject_an_empty_selection()
        {
            var searchService = new Mock<IBookCounterpartSearchService>();
            var commandQueue = new Mock<IManageCommandQueue>();

            var action = new BookCounterpartSearchController(searchService.Object, commandQueue.Object)
                .SearchOtherFormat(new BookCounterpartSearchRequest { BookIds = new List<int> { 0, -1 } });

            Assert.That(action.Result, Is.TypeOf<BadRequestObjectResult>());
            searchService.Verify(service => service.Resolve(It.IsAny<IEnumerable<int>>()), Times.Never);
            commandQueue.Verify(queue => queue.Push(
                It.IsAny<BookSearchCommand>(),
                It.IsAny<CommandPriority>(),
                It.IsAny<CommandTrigger>()), Times.Never);
        }
    }
}
