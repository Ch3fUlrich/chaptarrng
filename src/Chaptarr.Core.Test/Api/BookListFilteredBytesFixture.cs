using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text.Json;
using Chaptarr.Api.V1.Books;
using Chaptarr.Http.ErrorManagement;
using Chaptarr.Http.Middleware;
using Chaptarr.Http.REST;
using Dapper;
using Microsoft.AspNetCore.Diagnostics;
using Microsoft.AspNetCore.Http;
using NLog;
using NUnit.Framework;
using NzbDrone.Common.Serializer;
using NzbDrone.Core.AuthorStats;
using NzbDrone.Core.Books;
using NzbDrone.Core.Datastore;

namespace Chaptarr.Core.Test.Api
{
    [TestFixture]
    [NonParallelizable]
    public class BookListFilteredBytesFixture
    {
        private static readonly JsonSerializerOptions JsonOptions = STJson.GetSerializerSettings();

        [TestCase("ebook", null, null, null, "author,overview,links", 453)]
        [TestCase(null, false, null, null, null, 604)]
        [TestCase(null, true, null, null, null, 362)]
        [TestCase("ebook", true, 2, 100, null, 100)]
        [TestCase(null, null, 1, 100, null, 100)]
        [TestCase("ebook", null, 700, 100, null, 0)]
        public void general_filters_preserve_eager_response(string media, bool? monitored, int? offset, int? limit, string include, int count)
        {
            BookListSyntheticDatabase.WithLibrary(605, 300, (library, connection) =>
            {
                connection.Execute("""UPDATE "Books" SET "AuthorId" = 999 WHERE "Id" = 605""");
                var authors = library.Authors.GetAllAuthors().ToDictionary(author => author.Id);
                var stats = library.Statistics.AuthorStatistics(media).SelectMany(author => author.BookStatistics)
                    .ToDictionary(stat => stat.BookId);
                var books = library.Books.GetBooksForDisplay(mediaType: media)
                    .Where(book => authors.ContainsKey(book.AuthorId))
                    .Where(book => monitored != true || book.IsMonitored() ||
                        (stats.TryGetValue(book.Id, out var stat) && stat.BookFileCount > 0))
                    .ToList();
                var total = books.Count;
                if (offset.HasValue || limit.HasValue)
                {
                    books = books.OrderBy(book => book.Id).Skip(offset ?? 0).Take(limit ?? 1000).ToList();
                }
                else
                {
                    Assert.That(books.Select(book => book.Id), Is.Not.EqualTo(books.OrderBy(book => book.AuthorId).Select(book => book.Id)),
                        "The eager order must differ from the stable author order to exercise the regression.");
                }

                var files = library.Files.GetFilesByBooksForDisplay(books.Select(book => book.Id).ToList())
                    .ToLookup(file => file.Edition.BookId);
                foreach (var book in books)
                {
                    book.Author = authors[book.AuthorId];
                    book.BookFiles = files[book.Id].ToList();
                }

                var expected = Map(library.Controller, books, include != null, stats, include != null, include != null);
                Assert.That(expected.Count, Is.EqualTo(count));
                var actual = library.Controller.GetBooks(null, null, null, mediaType: media, monitored: monitored,
                    include: include, offset: offset, limit: limit);
                AssertBytes(actual, expected);
                Assert.That(library.Controller.Response.StatusCode, Is.EqualTo(200));
                Assert.That(library.Controller.Response.Headers["X-Total-Count"].ToString(),
                    Is.EqualTo(offset.HasValue || limit.HasValue ? total.ToString(System.Globalization.CultureInfo.InvariantCulture) : string.Empty));
            });
        }

        [TestCase(null, null, 600)]
        [TestCase("ebook", true, 212)]
        public void author_preserves_eager_response_and_all_edition_narrators(string media, bool? monitored, int count)
        {
            BookListSyntheticDatabase.WithLibrary(605, 600, (library, _) =>
            {
                var books = library.Books.GetBooksForDisplay(1, media);
                var author = library.Authors.GetAuthor(1);
                foreach (var book in books)
                {
                    book.Author = author;
                }

                if (monitored == true)
                {
                    books = books.Where(book => book.EbookMonitored || book.Editions.Any(edition => edition.BookFiles?.Any() == true)).ToList();
                }

                var expected = Map(library.Controller, books);
                foreach (var resource in expected)
                {
                    resource.AvailableNarrators = new List<string> { "Alternate Reader", "Synthetic Reader" };
                }

                Assert.That(expected.Count, Is.EqualTo(count));
                AssertBytes(library.Controller.GetBooks(1, null, null, mediaType: media, monitored: monitored), expected);
            });
        }

        [Test]
        public void bookshelf_author_list_uses_narrators_from_the_projected_work_id()
        {
            BookListSyntheticDatabase.WithLibrary(5, 5, (library, connection) =>
            {
                connection.Execute("""
                    CREATE TABLE "BookshelfLegacyIdentityMap" ("Source" TEXT, "EntityType" TEXT,
                        "SourceId" INTEGER, "TargetId" INTEGER, "MediaType" INTEGER);
                    INSERT INTO "BookshelfLegacyIdentityMap" VALUES ('BookshelfNG', 'Book', 5, 4, 0);
                    UPDATE "Editions" SET "Narrator" = 'Legacy Reader' WHERE "BookId" = 5;
                    """);
                var controller = library.Controller;
                controller.HttpContext.Items[ReadarrFacadeContext.ItemKey] =
                    new ReadarrFacadeContext("hc", null, "/api", isBookshelfCompatibility: true);

                var resource = controller.GetBooks(1, null, null, mediaType: "audiobook").Single();

                Assert.That(resource.Id, Is.EqualTo(5));
                Assert.That(resource.AvailableNarrators, Is.EqualTo(new[] { "Legacy Reader" }));
            }, useLegacyIdentityMap: true);
        }

        [TestCase(null, null)]
        [TestCase("ebook", true)]
        public void explicit_ids_preserve_eager_order_and_rich_mapping(string media, bool? monitored)
        {
            BookListSyntheticDatabase.WithLibrary(1100, 300, (library, _) =>
            {
                var ids = Enumerable.Range(1, 1100).Reverse().Append(2).ToList();
                var books = library.Books.GetBooks(ids).Where(book =>
                    (media == null || book.MediaType == BookMediaType.Ebook) &&
                    (monitored != true || book.IsMonitored() || book.Editions.Any(edition => edition.BookFiles?.Any() == true)))
                    .ToList();
                var expected = Map(library.Controller, books);
                Assert.That(expected.Count, Is.GreaterThan(256));
                AssertBytes(library.Controller.GetBooks(null, ids, null, mediaType: media, monitored: monitored), expected);
            });
        }

        [TestCase("SyNtHeTiC-BoOk-5", null, 5)]
        [TestCase("synthetic-book-4", "ebook", 5)]
        [TestCase("synthetic-missing", null, 0)]
        [TestCase("995", null, 0)]
        public void title_slug_preserves_eager_response(string slug, string media, int expectedId)
        {
            BookListSyntheticDatabase.WithLibrary(20, 10, (library, connection) =>
            {
                connection.Execute("""UPDATE "Books" SET "HardcoverBookId" = 'hc:8105' WHERE "Id" IN (4, 5)""");
                var books = library.Books.GetExistingBooks(new[] { expectedId });
                var expected = Map(library.Controller, books);
                Assert.That(expected.Select(book => book.Id), Is.EqualTo(expectedId == 0 ? Array.Empty<int>() : new[] { expectedId }));
                AssertBytes(library.Controller.GetBooks(null, null, null, titleSlug: slug, mediaType: media), expected);
            });
        }

        [TestCase("ebook", false, new[] { 5, 6 })]
        [TestCase("ebook", true, new[] { 6 })]
        [TestCase(null, true, new[] { 4, 6 })]
        public void numeric_provider_slug_preserves_work_and_edition_matches(string media, bool monitored, int[] expectedIds)
        {
            BookListSyntheticDatabase.WithLibrary(20, 10, (library, connection) =>
            {
                connection.Execute("""
                    UPDATE "Books" SET "HardcoverBookId" = 'hc:8105' WHERE "Id" IN (4, 5);
                    UPDATE "Editions" SET "HardcoverEditionId" = '8105' WHERE "Id" = 6;
                    """);
                library.Controller.HttpContext.Items[ReadarrFacadeContext.ItemKey] = new ReadarrFacadeContext("hc", media, "/ebook");
                var expected = Map(library.Controller, library.Books.GetExistingBooks(expectedIds));
                AssertBytes(library.Controller.GetBooks(null, null, null, titleSlug: "8105", monitored: monitored), expected);
            });
        }

        [TestCase(false)]
        [TestCase(true)]
        public void book_token_preserves_single_and_full_author_responses(bool includeAllAuthorBooks)
        {
            BookListSyntheticDatabase.WithLibrary(605, 600, (library, _) =>
            {
                var books = includeAllAuthorBooks ? library.Books.GetBooksByAuthor(1) : library.Books.GetExistingBooks(new[] { 5 });
                AssertBytes(library.Controller.GetBooks(null, null, "5", includeAllAuthorBooks: includeAllAuthorBooks),
                    Map(library.Controller, books));
            });
        }

        [Test]
        public void errors_are_raised_before_the_response_array_begins()
        {
            BookListSyntheticDatabase.WithLibrary(20, 10, (library, _) =>
            {
                AssertStatus(Assert.Throws<ApplicationException>(() => library.Controller.GetBooks(null, new List<int> { 2, 995 }, null)), 500);
                AssertStatus(Assert.Throws<ModelNotFoundException>(() => library.Controller.GetBooks(995, null, null)), 404);
                AssertStatus(Assert.Throws<BadRequestException>(() => library.Controller.GetBooks(null, null, null, mediaType: "invalid")), 400);
            });
        }

        private static void AssertStatus(Exception exception, int status)
        {
            using var body = new MemoryStream();
            var context = new DefaultHttpContext();
            context.Response.Body = body;
            context.Features.Set<IExceptionHandlerPathFeature>(new ExceptionHandlerFeature { Error = exception });
            new ChaptarrErrorPipeline(LogManager.GetCurrentClassLogger()).HandleException(context).GetAwaiter().GetResult();
            Assert.That(context.Response.StatusCode, Is.EqualTo(status));
        }

        [Test]
        public void partial_enumeration_can_be_disposed_before_a_second_request()
        {
            BookListSyntheticDatabase.WithLibrary(605, 600, (library, _) =>
            {
                var controller = library.Controller;
                using (var rows = controller.GetBooks(null, null, null, mediaType: "ebook").GetEnumerator())
                {
                    Assert.That(rows.MoveNext(), Is.True);
                    Assert.That(rows.Current.Id, Is.EqualTo(1));
                }

                var whole = controller.GetBooks(null, null, null, mediaType: "ebook").ToList();
                Assert.That(whole, Has.Count.EqualTo(454));
                Assert.That(whole[0].Id, Is.EqualTo(1));
            });
        }

        private static List<BookResource> Map(BookController controller, List<Book> books, bool author = false,
            IReadOnlyDictionary<int, BookStatistics> stats = null, bool overview = true, bool links = true)
        {
            var method = typeof(BookControllerWithSignalR).GetMethod("MapToResource",
                BindingFlags.Instance | BindingFlags.NonPublic, null,
                new[] { typeof(List<Book>), typeof(bool), typeof(IReadOnlyDictionary<int, BookStatistics>), typeof(bool), typeof(bool) }, null);
            return (List<BookResource>)method.Invoke(controller, new object[] { books, author, stats, overview, links });
        }

        private static void AssertBytes(IEnumerable<BookResource> actual, IEnumerable<BookResource> expected)
        {
            Assert.That(JsonSerializer.SerializeToUtf8Bytes(actual, JsonOptions),
                Is.EqualTo(JsonSerializer.SerializeToUtf8Bytes(expected, JsonOptions)));
        }
    }
}
