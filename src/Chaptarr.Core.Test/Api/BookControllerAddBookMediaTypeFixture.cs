using System.Collections.Generic;
using System.Threading.Tasks;
using Chaptarr.Api.V1.Author;
using Chaptarr.Api.V1.Books;
using Chaptarr.Http.Middleware;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc;
using Moq;
using NLog;
using NUnit.Framework;
using NzbDrone.Core.AuthorStats;
using NzbDrone.Core.Books;
using NzbDrone.Core.MediaCover;
using NzbDrone.Core.RootFolders;
using NzbDrone.Core.Validation;

namespace Chaptarr.Core.Test.Api
{
    [TestFixture]
    public class BookControllerAddBookMediaTypeFixture
    {
        [TestCase("ebook", "audiobook", "audiobook")]
        [TestCase("ebook", null, "audiobook")]
        [TestCase("audiobook", "ebook", "ebook")]
        public async Task should_keep_add_book_on_the_format_selected_by_its_facade(
            string facadeMediaType,
            string queryMediaType,
            string bodyMediaType)
        {
            var addedBooks = new List<Book>();
            Book addedBook = null;
            var addBookService = new Mock<IAddBookService>();
            addBookService
                .Setup(service => service.AddBook(It.IsAny<Book>(), It.IsAny<bool>()))
                .Returns<Book, bool>((book, _) =>
                {
                    book.Id = 41;
                    addedBook = book;
                    addedBooks.Add(book);
                    return Task.FromResult(book);
                });

            var bookService = new Mock<IBookService>();
            bookService.Setup(service => service.GetBook(It.IsAny<int>())).Returns<int>(_ => addedBook);

            var rootFolderService = new Mock<IRootFolderService>();
            rootFolderService.Setup(service => service.All()).Returns(new List<RootFolder>());

            var authorStatistics = new Mock<IAuthorStatisticsService>();
            authorStatistics.Setup(service => service.AuthorStatistics(It.IsAny<string>()))
                .Returns(new List<AuthorStatistics>());

            var seriesLinks = new Mock<ISeriesBookLinkService>();
            seriesLinks.Setup(service => service.GetLinksByBook(It.IsAny<List<int>>()))
                .Returns(new List<SeriesBookLink>());

            var controller = new BookController(
                authorService: new Mock<IAuthorService>().Object,
                bookService: bookService.Object,
                addBookService: addBookService.Object,
                editionService: null,
                editionSelector: null,
                seriesBookLinkService: seriesLinks.Object,
                authorStatisticsService: authorStatistics.Object,
                mediaFileService: null,
                coverMapper: new Mock<IMapCoversToLocal>().Object,
                mediaCoverProxy: null,
                upgradableSpecification: null,
                signalRBroadcaster: null,
                commandQueueManager: null,
                eventAggregator: null,
                metadataProfileService: null,
                qualityProfileService: null,
                rootFolderService: rootFolderService.Object,
                qualityProfileExistsValidator: new QualityProfileExistsValidator(null),
                metadataProfileExistsValidator: new MetadataProfileExistsValidator(null),
                logger: LogManager.GetCurrentClassLogger());

            var httpContext = new DefaultHttpContext();
            httpContext.Items[ReadarrFacadeContext.ItemKey] = new ReadarrFacadeContext(
                "hc",
                facadeMediaType,
                $"/readarr/hc/{facadeMediaType}");
            controller.ControllerContext = new ControllerContext { HttpContext = httpContext };

            var resource = new BookResource
            {
                Title = "Format scoped request fixture",
                MediaType = bodyMediaType,
                HardcoverBookId = "hc:4501",
                Author = new AuthorResource
                {
                    AuthorName = "Format scoped author fixture",
                    ForeignAuthorId = "hc:7501"
                }
            };

            await controller.AddBook(queryMediaType, resource);

            Assert.That(addedBooks, Has.Count.EqualTo(1));
            Assert.That(addedBooks[0].MediaType, Is.EqualTo(
                facadeMediaType == "ebook" ? BookMediaType.Ebook : BookMediaType.Audiobook));
            addBookService.Verify(service => service.AddBook(It.IsAny<Book>(), true), Times.Once);
        }
    }
}
