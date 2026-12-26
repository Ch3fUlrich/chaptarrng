using System.Collections.Generic;
using System.Linq;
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
using NzbDrone.Core.MediaCover.Commands;
using NzbDrone.Core.MediaFiles;
using MediaCoverModel = NzbDrone.Core.MediaCover.MediaCover;
using NzbDrone.Core.Messaging.Commands;
using NzbDrone.Core.Validation;

namespace Chaptarr.Core.Test.Api
{
    [TestFixture]
    public class BookControllerPagedResourceFixture
    {
        [Test]
        public void should_return_the_requested_page_and_full_library_count()
        {
            var bookService = new Mock<IBookService>();
            bookService
                .Setup(service => service.GetBooksPaged(150, 100, "bookshelfTitle", "ASC", false, null, null, null, null, null))
                .Returns(new PagedBookResource
                {
                    Records = new List<Book>(),
                    TotalCount = 321,
                    Offset = 150,
                    PageSize = 100
                });

            var controller = CreateController(bookService.Object);

            var action = controller.GetBooksPaged(offset: 150, pageSize: 100);
            var result = action.Result as OkObjectResult;
            Assert.That(result, Is.Not.Null);
            var page = (PagedBookApiResource)result!.Value!;

            Assert.Multiple(() =>
            {
                Assert.That(page.Offset, Is.EqualTo(150));
                Assert.That(page.PageSize, Is.EqualTo(100));
                Assert.That(page.TotalCount, Is.EqualTo(321));
                Assert.That(page.Records, Is.Empty);
            });

            bookService.Verify(service => service.GetBooksPaged(150, 100, "bookshelfTitle", "ASC", false, null, null, null, null, null), Times.Once);
        }

        [Test]
        public void should_preserve_bookshelf_default_page_resource_contract()
        {
            var bookService = new Mock<IBookService>();
            bookService
                .Setup(service => service.GetBooksPaged(0, 50, "bookshelfTitle", "ASC", false, null, null, null, null, null))
                .Returns(new PagedBookResource
                {
                    Records = new List<Book>
                    {
                        new Book
                        {
                            Id = 10,
                            AuthorId = 20,
                            Title = "Fixture book",
                            Links = new List<Links> { new Links { Name = "Source", Url = "https://example.org/book" } },
                            Author = new Author { Id = 20, Name = "Fixture author" }
                        }
                    },
                    TotalCount = 1,
                    Offset = 0,
                    PageSize = 50
                });

            var controller = CreateController(bookService.Object);
            var result = controller.GetBooksPaged().Result as OkObjectResult;
            Assert.That(result, Is.Not.Null);

            var page = (PagedBookApiResource)result!.Value!;
            Assert.Multiple(() =>
            {
                Assert.That(page.PageSize, Is.EqualTo(50));
                Assert.That(page.Records, Has.Count.EqualTo(1));
                Assert.That(page.Records.Single().Author?.Id, Is.EqualTo(20));
                Assert.That(page.Records.Single().Links?.Any(link => link.Name == "Source"), Is.True);
            });

            bookService.Verify(service => service.GetBooksPaged(0, 50, "bookshelfTitle", "ASC", false, null, null, null, null, null), Times.Once);
        }

        [Test]
        public void should_load_native_availability_for_the_entire_page_in_one_call()
        {
            var bookService = new Mock<IBookService>();
            bookService.Setup(service => service.GetBooksPaged(0, 50, "bookshelfTitle", "ASC", false, null, null, null, null, null))
                .Returns(new PagedBookResource
                {
                    Records = new List<Book>
                    {
                        new Book { Id = 20, Title = "The Lantern Workshop", LanguageCode = "deu" },
                        new Book { Id = 21, Title = "Harbor Instruments" }
                    },
                    TotalCount = 2,
                    PageSize = 50
                });
            var files = new Mock<IMediaFileService>(MockBehavior.Strict);
            files.Setup(service => service.GetFilesByBooksForDisplay(It.Is<List<int>>(ids => ids.SequenceEqual(new[] { 20, 21 }))))
                .Returns(new List<BookFile>
                {
                    new BookFile { Path = "/library/lantern.epub", Edition = new Edition { BookId = 20 } }
                });
            var controller = CreateController(bookService.Object, mediaFileService: files.Object);

            var result = (OkObjectResult)controller.GetBooksPaged().Result;
            var page = (PagedBookApiResource)result.Value;
            Assert.Multiple(() =>
            {
                Assert.That(page.Records[0].Availability.CanRead, Is.True);
                Assert.That(page.Records[0].Availability.Languages, Is.EqualTo(new[] { "deu" }));
                Assert.That(page.Records[1].Availability.CanRead, Is.False);
                Assert.That(page.Records[1].Availability.CanListen, Is.False);
            });
            files.VerifyAll();
        }

        [Test]
        public void should_load_display_files_when_getting_author_works()
        {
            var bookService = new Mock<IBookService>();
            bookService.Setup(service => service.GetBooksByAuthor(10))
                .Returns(new List<Book>
                {
                    new Book { Id = 20, AuthorId = 10, Title = "Amber Lantern", MediaType = BookMediaType.Ebook, BaseBookId = "hc:amber-lantern" },
                    new Book { Id = 21, AuthorId = 10, Title = "Amber Lantern", MediaType = BookMediaType.Audiobook, BaseBookId = "hc:amber-lantern" }
                });

            var files = new Mock<IMediaFileService>(MockBehavior.Strict);
            files.Setup(service => service.GetFilesByBooksForDisplay(It.Is<List<int>>(ids => ids.SequenceEqual(new[] { 20, 21 }))))
                .Returns(new List<BookFile>
                {
                    new BookFile { Path = "/library/amber-lantern.epub", Edition = new Edition { BookId = 20 } }
                });

            var controller = CreateController(bookService.Object, mediaFileService: files.Object);

            var result = controller.GetWorks(10);

            Assert.That(result.Result, Is.Null);
            var versions = result.Value.Single().Versions;
            Assert.Multiple(() =>
            {
                Assert.That(versions.Single(v => v.BookId == 20).HasFiles, Is.True);
                Assert.That(versions.Single(v => v.BookId == 21).HasFiles, Is.False);
            });
            files.VerifyAll();
        }

        [Test]
        public void should_accept_the_configured_maximum_page_size_and_reject_larger_requests()
        {
            var bookService = new Mock<IBookService>();
            bookService
                .Setup(service => service.GetBooksPaged(0, 1000, "bookshelfTitle", "ASC", false, null, null, null, null, null))
                .Returns(new PagedBookResource
                {
                    Records = new List<Book>(),
                    TotalCount = 0,
                    Offset = 0,
                    PageSize = 1000
                });

            var controller = CreateController(bookService.Object);
            var accepted = controller.GetBooksPaged(offset: 0, pageSize: 1000).Result as OkObjectResult;
            Assert.That(accepted, Is.Not.Null);
            Assert.That(((PagedBookApiResource)accepted!.Value!).PageSize, Is.EqualTo(1000));

            var rejected = controller.GetBooksPaged(offset: 0, pageSize: 1001).Result as BadRequestObjectResult;
            Assert.That(rejected, Is.Not.Null);
            bookService.Verify(service => service.GetBooksPaged(0, 1000, "bookshelfTitle", "ASC", false, null, null, null, null, null), Times.Once);
        }

        [Test]
        public void should_resolve_a_migrated_bookshelf_id_to_the_requested_media_type()
        {
            var legacyIdentityMap = CreateLegacyIdentityMapMock();
            legacyIdentityMap
                .Setup(service => service.ResolveBookIds(It.Is<IEnumerable<int>>(ids => ids.SequenceEqual(new[] { 30 })), BookMediaType.Ebook))
                .Returns(new List<int> { 31 });
            var bookService = new Mock<IBookService>();
            bookService.Setup(service => service.GetRequestedListRows(It.Is<List<int>>(ids => ids.SequenceEqual(new[] { 31 }))))
                .Returns(new List<BookListRow> { new() { Id = 31, MediaType = BookMediaType.Ebook } });
            bookService
                .Setup(service => service.GetExistingBooks(It.Is<IEnumerable<int>>(ids => ids.SequenceEqual(new[] { 31 }))))
                .Returns(new List<Book>
                {
                    new Book
                    {
                        Id = 31,
                        AuthorId = 20,
                        MediaType = BookMediaType.Ebook,
                        Title = "Fixture ebook",
                        CleanTitle = "fixture ebook",
                        TitleSlug = "fixture-ebook"
                    }
                });

            var controller = CreateController(bookService.Object, legacyIdentityMap.Object);
            var books = controller.GetBooks(authorId: null, bookIds: new List<int> { 30 }, bookId: null, mediaType: "ebook");

            Assert.That(books.Select(book => book.Id), Is.EqualTo(new[] { 31 }));
            legacyIdentityMap.Verify(service => service.ResolveBookIds(It.IsAny<IEnumerable<int>>(), BookMediaType.Ebook), Times.Once);
            bookService.Verify(service => service.GetExistingBooks(It.Is<IEnumerable<int>>(ids => ids.SequenceEqual(new[] { 31 }))), Times.Once);
        }

        [Test]
        public void should_resolve_a_migrated_bookshelf_id_when_getting_one_book_by_id()
        {
            var legacyIdentityMap = CreateLegacyIdentityMapMock();
            legacyIdentityMap
                .Setup(service => service.ResolveBookIds(It.Is<IEnumerable<int>>(ids => ids.SequenceEqual(new[] { 30 })), BookMediaType.Ebook))
                .Returns(new List<int> { 31 });

            var bookService = new Mock<IBookService>();
            bookService
                .Setup(service => service.GetExistingBooks(It.Is<IEnumerable<int>>(ids => ids.SequenceEqual(new[] { 31 }))))
                .Returns(new List<Book>
                {
                    new Book
                    {
                        Id = 31,
                        AuthorId = 20,
                        MediaType = BookMediaType.Ebook,
                        Title = "Fixture ebook",
                        CleanTitle = "fixture ebook",
                        TitleSlug = "fixture-ebook"
                    }
                });

            var controller = CreateController(bookService.Object, legacyIdentityMap.Object);
            controller.ControllerContext.HttpContext.Request.QueryString = new QueryString("?mediaType=ebook");

            var result = controller.GetResourceByIdWithErrorHandler(30);

            Assert.That(result.Value?.Id, Is.EqualTo(31));
            legacyIdentityMap.Verify(service => service.ResolveBookIds(It.Is<IEnumerable<int>>(ids => ids.SequenceEqual(new[] { 30 })), BookMediaType.Ebook), Times.Once);
        }

        [Test]
        public void should_keep_the_legacy_cached_cover_url_for_a_migrated_bookshelf_book()
        {
            var legacyIdentityMap = CreateLegacyIdentityMapMock();
            legacyIdentityMap
                .Setup(service => service.ResolveBookIds(It.Is<IEnumerable<int>>(ids => ids.SequenceEqual(new[] { 30 })), BookMediaType.Ebook))
                .Returns(new List<int> { 31 });
            legacyIdentityMap
                .Setup(service => service.ResolveBookIds(It.Is<IEnumerable<int>>(ids => ids.SequenceEqual(new[] { 30 })), null))
                .Returns(new List<int> { 31 });
            legacyIdentityMap
                .Setup(service => service.GetMappingsByTargetIds("Book", It.Is<IEnumerable<int>>(ids => ids.SequenceEqual(new[] { 31 }))))
                .Returns(new List<BookshelfLegacyIdentityMapEntry>
                {
                    new() { SourceId = 30, TargetId = 31 }
                });

            var migratedBook = new Book
            {
                Id = 31,
                AuthorId = 20,
                MediaType = BookMediaType.Ebook,
                Title = "Fixture ebook",
                CleanTitle = "fixture ebook",
                TitleSlug = "fixture-ebook",
                Editions = new List<Edition>
                {
                    new()
                    {
                        Monitored = true,
                        Images = new List<MediaCoverModel>
                        {
                            new(MediaCoverTypes.Cover, "https://images.example/cover.jpg")
                        }
                    }
                }
            };

            var bookService = new Mock<IBookService>();
            bookService
                .Setup(service => service.GetExistingBooks(It.Is<IEnumerable<int>>(ids => ids.SequenceEqual(new[] { 31 }))))
                .Returns(new List<Book> { migratedBook });
            bookService
                .Setup(service => service.GetBooks(It.Is<IEnumerable<int>>(ids => ids.SequenceEqual(new[] { 31 }))))
                .Returns(new List<Book> { migratedBook });

            var controller = CreateController(bookService.Object, legacyIdentityMap.Object);
            controller.ControllerContext.HttpContext.Request.QueryString = new QueryString("?mediaType=ebook");

            var result = controller.GetResourceByIdWithErrorHandler(30);

            Assert.That(result.Value?.Images?.Single().Url, Is.EqualTo("/MediaCover/Books/30/cover.jpg"));
        }

        [TestCase(false, false)]
        [TestCase(true, false)]
        [TestCase(true, true)]
        public void should_keep_legacy_work_identity_monitoring_statistics_and_cover_across_chunks(bool splitFormats, bool filtered)
        {
            var ids = Enumerable.Range(31, splitFormats ? 257 : 1).ToList();
            var legacyMappings = new List<BookshelfLegacyIdentityMapEntry> { new() { SourceId = 30, TargetId = 31 } };
            var statistics = new List<BookStatistics> { new() { BookId = 31, BookFileCount = 1 } };
            var legacyIdentityMap = CreateLegacyIdentityMapMock();
            legacyIdentityMap.Setup(service => service.GetMappingsByTargetIds("Book", It.IsAny<IEnumerable<int>>()))
                .Returns((string _, IEnumerable<int> bookIds) =>
                {
                    var requested = bookIds.ToHashSet();
                    return legacyMappings.Where(mapping => requested.Contains(mapping.TargetId)).ToList();
                });

            var books = ids.ToDictionary(id => id, id => new Book
            {
                Id = id,
                AuthorId = 20,
                MediaType = BookMediaType.Audiobook,
                Title = "Fixture audiobook",
                CleanTitle = "fixture audiobook",
                TitleSlug = "fixture-audiobook",
                HardcoverBookId = $"hc:{id}"
            });
            books[31].Editions = new List<Edition>
            {
                new()
                {
                    Monitored = true,
                    Images = new List<MediaCoverModel> { new(MediaCoverTypes.Cover, "https://images.example/cover.jpg") }
                }
            };
            if (splitFormats)
            {
                var counterpart = books[ids[^1]];
                counterpart.MediaType = BookMediaType.Ebook;
                counterpart.EbookMonitored = true;
                legacyMappings.Add(new BookshelfLegacyIdentityMapEntry { SourceId = 30, TargetId = counterpart.Id });
                statistics.Add(new BookStatistics { BookId = counterpart.Id, BookFileCount = 2 });
            }

            var bookService = new Mock<IBookService>();
            bookService.Setup(service => service.GetDisplayListRows(null, null, false)).Returns(() => ids.Select(id => new BookListRow { Id = id }).ToList());
            bookService.Setup(service => service.GetGeneralListIds()).Returns(ids);
            bookService.Setup(service => service.GetGeneralListChunk(It.IsAny<List<int>>()))
                .Returns((List<int> chunk) => chunk.Select(id => books[id]).ToList());

            var authors = new List<Author> { new() { Id = 20, Name = "Fixture author" } };
            var authorService = new Mock<IAuthorService>();
            authorService.Setup(service => service.GetExistingAuthors(It.IsAny<IEnumerable<int>>())).Returns(authors);

            var controller = CreateController(bookService.Object, legacyIdentityMap.Object,
                authorService: authorService.Object, bookshelfStatistics: statistics);
            var result = controller.GetBooks(authorId: null, bookIds: null, bookId: null, monitored: filtered ? false : null).ToList();

            Assert.That(result.Select(book => book.Id), Is.EqualTo(new[] { 30 }.Concat(splitFormats ? ids.Skip(1).SkipLast(1) : Enumerable.Empty<int>())));
            Assert.That(result[0].Monitored, Is.EqualTo(splitFormats));
            Assert.That(result[0].Statistics.BookFileCount, Is.EqualTo(splitFormats ? 3 : 1));
            Assert.That(result[0].Images?.Single().Url, Is.EqualTo("/MediaCover/Books/30/cover.jpg"));
        }

        [Test]
        public void should_download_media_for_every_format_of_an_unscoped_migrated_book_id()
        {
            var legacyIdentityMap = CreateLegacyIdentityMapMock();
            legacyIdentityMap
                .Setup(service => service.ResolveBookIds(It.Is<IEnumerable<int>>(ids => ids.SequenceEqual(new[] { 30 })), null))
                .Returns(new List<int> { 30, 31 });
            var commandQueue = new Mock<IManageCommandQueue>();
            var controller = CreateController(
                new Mock<IBookService>().Object,
                legacyIdentityMap.Object,
                commandQueue.Object);

            var result = controller.DownloadBookMedia(30);

            Assert.That(result, Is.TypeOf<AcceptedResult>());
            commandQueue.Verify(queue => queue.Push(
                It.Is<DownloadBookMediaCommand>(command => command.BookIds.SequenceEqual(new[] { 30, 31 })),
                CommandPriority.Normal,
                CommandTrigger.Unspecified), Times.Once);
        }

        private static BookController CreateController(
            IBookService bookService,
            IBookshelfLegacyIdentityMapService legacyIdentityMap = null,
            IManageCommandQueue commandQueue = null,
            IAuthorService authorService = null,
            IMediaFileService mediaFileService = null,
            List<BookStatistics> bookshelfStatistics = null)
        {
            var seriesLinks = new Mock<ISeriesBookLinkService>();
            seriesLinks.Setup(service => service.GetLinksByBook(It.IsAny<List<int>>()))
                .Returns(new List<SeriesBookLink>());

            var authorStatistics = new Mock<IAuthorStatisticsService>();
            authorStatistics.Setup(service => service.AuthorStatistics(It.IsAny<string>()))
                .Returns(new List<AuthorStatistics>());
            authorStatistics.Setup(service => service.BookshelfAuthorStatistics())
                .Returns(bookshelfStatistics == null
                    ? new List<AuthorStatistics>()
                    : new List<AuthorStatistics> { new() { AuthorId = 20, BookStatistics = bookshelfStatistics } });

            var legacyCovers = new MediaCoverService(null, null, null, null,
                Mock.Of<NzbDrone.Common.Disk.IDiskProvider>(),
                Mock.Of<NzbDrone.Common.EnvironmentInfo.IAppFolderInfo>(info => info.AppDataFolder == "/fixture/config"),
                null, null, Mock.Of<NzbDrone.Core.Configuration.IConfigFileProvider>(), null, null, LogManager.GetCurrentClassLogger());
            var coverMapper = new Mock<IMapCoversToLocal>();
            coverMapper.Setup(mapper => mapper.ConvertToBookshelfLocalUrls(It.IsAny<int>(), It.IsAny<MediaCoverEntity>(), It.IsAny<IEnumerable<MediaCoverModel>>()))
                .Callback<int, MediaCoverEntity, IEnumerable<MediaCoverModel>>(legacyCovers.ConvertToBookshelfLocalUrls);

            mediaFileService ??= Mock.Of<IMediaFileService>(service =>
                service.GetFilesByBooksForDisplay(It.IsAny<List<int>>()) == new List<BookFile>());

            var controller = new BookController(
                authorService: authorService,
                bookService: bookService,
                addBookService: null,
                editionService: null,
                editionSelector: null,
                seriesBookLinkService: seriesLinks.Object,
                authorStatisticsService: authorStatistics.Object,
                mediaFileService: mediaFileService,
                coverMapper: coverMapper.Object,
                mediaCoverProxy: null,
                upgradableSpecification: null,
                signalRBroadcaster: null,
                commandQueueManager: commandQueue,
                eventAggregator: null,
                metadataProfileService: null,
                qualityProfileService: null,
                rootFolderService: null,
                qualityProfileExistsValidator: new QualityProfileExistsValidator(null),
                metadataProfileExistsValidator: new MetadataProfileExistsValidator(null),
                logger: LogManager.GetCurrentClassLogger(),
                bookshelfLegacyIdentityMapService: legacyIdentityMap);
            var context = new DefaultHttpContext();
            if (legacyIdentityMap != null)
            {
                context.Items[ReadarrFacadeContext.ItemKey] = new ReadarrFacadeContext("hc", null, "/api", isBookshelfCompatibility: true);
            }

            controller.ControllerContext = new ControllerContext { HttpContext = context };
            return controller;
        }

        private static Mock<IBookshelfLegacyIdentityMapService> CreateLegacyIdentityMapMock()
        {
            var identityMap = new Mock<IBookshelfLegacyIdentityMapService>();
            identityMap
                .Setup(service => service.GetMappingsByTargetIds(It.IsAny<string>(), It.IsAny<IEnumerable<int>>()))
                .Returns(new List<BookshelfLegacyIdentityMapEntry>());
            return identityMap;
        }
    }
}
