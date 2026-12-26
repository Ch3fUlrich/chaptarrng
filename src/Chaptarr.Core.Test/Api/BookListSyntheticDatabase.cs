using System;
using System.Collections.Generic;
using System.IO;
using Chaptarr.Api.V1.Books;
using Dapper;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Data.Sqlite;
using Moq;
using NLog;
using NzbDrone.Common.Cache;
using NzbDrone.Core.AuthorStats;
using NzbDrone.Core.Books;
using NzbDrone.Core.Datastore;
using NzbDrone.Core.MediaCover;
using NzbDrone.Core.MediaFiles;
using NzbDrone.Core.Messaging.Events;
using NzbDrone.Core.RootFolders;
using NzbDrone.Core.Validation;

namespace Chaptarr.Core.Test.Api
{
    internal static class BookListSyntheticDatabase
    {
        internal sealed record Library(BookController Controller, IBookService Books, IAuthorService Authors,
            IEditionService Editions, IMediaFileService Files, IAuthorStatisticsService Statistics);

        internal static void WithLibrary(int count, int largestAuthorCount, Action<Library, SqliteConnection> run,
            bool useLegacyIdentityMap = false)
        {
            if (TableMapping.Mapper.TableMap.Count == 0)
            {
                TableMapping.Map();
            }

            var directory = Directory.CreateTempSubdirectory("book-list-");
            try
            {
                var connectionString = new SqliteConnectionStringBuilder
                {
                    DataSource = Path.Combine(directory.FullName, "library.sqlite"),
                    Pooling = false
                }.ToString();
                SqliteConnection Open()
                {
                    var connection = new SqliteConnection(connectionString);
                    connection.Open();
                    return connection;
                }

                using var connection = Open();
                Seed(connection, count, largestAuthorCount);
                var database = new MainDatabase(new Database("main", Open));
                var logger = LogManager.GetCurrentClassLogger();
                var events = Mock.Of<IEventAggregator>();
                var authors = BookControllerAuthorListFixture.CreateDatabaseAuthorService(new AuthorRepository(database, events, logger));
                var editions = new EditionService(new EditionRepository(database, events), events, logger);
                var series = new SeriesBookLinkRepository(database, events);
                var files = new MediaFileService(new MediaFileRepository(database, events), events, null, logger);
                var roots = new Mock<IRootFolderService>();
                roots.Setup(service => service.All()).Returns(new List<RootFolder> { new RootFolder { FolderType = FolderType.Mixed } });
                var books = new BookService(new BookRepository(database, events), editions, events, authors, files,
                    roots.Object, series, multiCopySeriesService: null, logger: logger);
                var statistics = new AuthorStatisticsService(new AuthorStatisticsRepository(database), new CacheManager());
                var controller = new BookController(authors, books, addBookService: null, editionService: editions,
                    editionSelector: null, seriesBookLinkService: new SeriesBookLinkService(series),
                    authorStatisticsService: statistics,
                    mediaFileService: files, coverMapper: Mock.Of<IMapCoversToLocal>(), mediaCoverProxy: null, upgradableSpecification: null,
                    signalRBroadcaster: null, commandQueueManager: null, eventAggregator: events, metadataProfileService: null,
                    qualityProfileService: null, rootFolderService: roots.Object, qualityProfileExistsValidator: new QualityProfileExistsValidator(null),
                    metadataProfileExistsValidator: new MetadataProfileExistsValidator(null), logger: logger,
                    bookshelfLegacyIdentityMapService: useLegacyIdentityMap ? new BookshelfLegacyIdentityMapService(database) : null);
                controller.ControllerContext = new ControllerContext { HttpContext = new DefaultHttpContext() };
                run(new Library(controller, books, authors, editions, files, statistics), connection);
            }
            finally
            {
                directory.Delete(recursive: true);
            }
        }

        private static void Seed(SqliteConnection connection, int count, int largestAuthorCount)
        {
            BookControllerAuthorListFixture.CreateGeneralListSchema<Author>(connection);
            BookControllerAuthorListFixture.CreateGeneralListSchema<Book>(connection);
            BookControllerAuthorListFixture.CreateGeneralListSchema<Edition>(connection);
            BookControllerAuthorListFixture.CreateGeneralListSchema<BookFile>(connection);
            BookControllerAuthorListFixture.CreateGeneralListSchema<SeriesBookLink>(connection);

            // Assign author slots to odd IDs first, then even IDs, preserving the size of each author.
            connection.Execute("""
                WITH RECURSIVE ids(id) AS (SELECT 1 UNION ALL SELECT id + 1 FROM ids WHERE id < @count),
                slots AS (SELECT id, CASE WHEN id % 2 = 1 THEN (id + 1) / 2 ELSE (@count + 1) / 2 + id / 2 END AS slot FROM ids)
                INSERT INTO "Books" ("Id", "AuthorId", "Title", "TitleSlug", "Overview", "MediaType", "EbookMonitored", "AudiobookMonitored")
                SELECT id, CASE WHEN slot <= @largestAuthorCount THEN 1 ELSE 2 + (slot - @largestAuthorCount - 1) / 100 END,
                    'Synthetic Book ' || id, 'synthetic-book-' || id, @overview,
                    CASE WHEN id % 4 = 0 THEN 0 ELSE 1 END, id % 3 = 0, id % 2 = 0
                FROM slots;

                INSERT INTO "Authors" ("Id", "Name", "CleanName")
                SELECT DISTINCT "AuthorId", 'Synthetic Author ' || "AuthorId", 'synthetic author ' || "AuthorId" FROM "Books";

                INSERT INTO "Editions" ("Id", "BookId", "Title", "Monitored", "Language", "IsEbook", "Narrator", "Overview", "Images")
                SELECT "Id", "Id", "Title" || ' Primary', 1, 'en', "MediaType", 'Synthetic Reader', @overview, @images FROM "Books"
                UNION ALL
                SELECT "Id" + @count, "Id", "Title" || ' Alternate', 0, 'en', "MediaType", 'Alternate Reader', @overview, @images FROM "Books";

                INSERT INTO "BookFiles" ("Id", "EditionId", "Path", "Size", "DurationSeconds")
                SELECT "Id", "Id", 'synthetic/book-' || "Id" || CASE WHEN "MediaType" = 1 THEN '.epub' ELSE '.m4b' END, 4096, 600
                FROM "Books" WHERE "Id" % 5 = 0;

                CREATE INDEX "IX_Books_MediaType_AudiobookMonitored" ON "Books" ("MediaType", "AudiobookMonitored", "AuthorId");
                CREATE INDEX "IX_Books_MediaType_EbookMonitored" ON "Books" ("MediaType", "EbookMonitored", "AuthorId");
                CREATE INDEX "IX_Books_MediaType_TitleSort" ON "Books" ("MediaType", LOWER(COALESCE("CleanTitle", "Title", '')), "Id", "CleanTitle", "Title");
                CREATE INDEX "IX_Books_AuthorId_Id" ON "Books" ("AuthorId", "Id");
                CREATE INDEX "IX_Books_AuthorId_Title" ON "Books" ("AuthorId", "Title");
                CREATE INDEX "IX_Books_AuthorId" ON "Books" ("AuthorId");
                CREATE INDEX "IX_Books_MediaType" ON "Books" ("MediaType");
                CREATE INDEX "IX_Editions_BookId" ON "Editions" ("BookId");
                CREATE INDEX "IX_BookFiles_EditionId" ON "BookFiles" ("EditionId");
                """, new
            {
                count,
                largestAuthorCount,
                overview = string.Concat(System.Linq.Enumerable.Repeat("A synthetic catalogue entry for response testing. ", 12)),
                images = """[{"coverType":"cover","url":"https://example.invalid/fixture-cover.jpg"}]"""
            });
        }
    }
}
