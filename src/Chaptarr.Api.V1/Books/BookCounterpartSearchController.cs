using System.Collections.Generic;
using System.Linq;
using Chaptarr.Http;
using Microsoft.AspNetCore.Mvc;
using NzbDrone.Core.Books;
using NzbDrone.Core.IndexerSearch;
using NzbDrone.Core.Messaging.Commands;

namespace Chaptarr.Api.V1.Books
{
    public sealed class BookCounterpartSearchRequest
    {
        public List<int> BookIds { get; set; }
    }

    public sealed class BookCounterpartSearchResponse
    {
        public int? CommandId { get; set; }
        public int QueuedBookCount { get; set; }
        public int SkippedBookCount { get; set; }
    }

    [V1ApiController("book")]
    public class BookCounterpartSearchController : Controller
    {
        private readonly IBookCounterpartSearchService _counterpartSearchService;
        private readonly IManageCommandQueue _commandQueueManager;

        public BookCounterpartSearchController(
            IBookCounterpartSearchService counterpartSearchService,
            IManageCommandQueue commandQueueManager)
        {
            _counterpartSearchService = counterpartSearchService;
            _commandQueueManager = commandQueueManager;
        }

        [HttpPost("search-other-format")]
        [Consumes("application/json")]
        public ActionResult<BookCounterpartSearchResponse> SearchOtherFormat([FromBody] BookCounterpartSearchRequest request)
        {
            var requestedIds = request?.BookIds?.Where(id => id > 0).Distinct().ToList() ?? new List<int>();
            if (requestedIds.Count == 0)
            {
                return BadRequest(new { message = "At least one book ID is required." });
            }

            var resolved = _counterpartSearchService.Resolve(requestedIds);
            var command = resolved.BookIds.Count == 0
                ? null
                : _commandQueueManager.Push(new BookSearchCommand(resolved.BookIds), trigger: CommandTrigger.Manual);

            return Accepted(new BookCounterpartSearchResponse
            {
                CommandId = command?.Id,
                QueuedBookCount = resolved.BookIds.Count,
                SkippedBookCount = resolved.SkippedBookCount
            });
        }
    }
}
