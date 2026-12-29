using System.Collections.Generic;
using System.IO;
using Dapper;
using Microsoft.Data.Sqlite;
using Moq;
using NLog;
using NUnit.Framework;
using NzbDrone.Common.Disk;
using NzbDrone.Core.Books;
using NzbDrone.Core.Datastore;
using NzbDrone.Core.MediaFiles;
using NzbDrone.Core.MediaFiles.BookImport;
using NzbDrone.Core.Parser.Model;
using NzbDrone.Core.Organizer;
using NzbDrone.Core.Qualities;

namespace Chaptarr.Core.Test.MediaFiles
{
    [TestFixture]
    public class EmptyShelfMountFixture
    {
        [TestCase(true, true, false)]
        [TestCase(false, true, false)]
        [TestCase(true, false, false)]
        [TestCase(true, false, true)]
        public void only_a_new_empty_shelf_can_accept_imports(bool tracked, bool routed, bool ebook)
        {
            var root = Path.GetFullPath("Example Shelf");
            var authorFolder = Path.Combine(root, "Example Writer");
            var disk = Mock.Of<IDiskProvider>(x => x.FolderExists(root) && x.FolderEmpty(root));
            var author = new Author { AudiobookRootFolderPath = root, AudiobookPath = authorFolder, EbookRootFolderPath = root, EbookPath = authorFolder };
            var quality = ebook ? Quality.EPUB : Quality.M4B;
            var pathBuilder = Mock.Of<IBuildAuthorPaths>(x =>
                x.BuildPathForQuality(author, quality, false) == authorFolder);
            var paths = tracked ? new List<BookFile> { new() { Path = Path.Combine(authorFolder, "Old.m4b"), EditionId = 7 } } : new List<BookFile>();
            var media = Mock.Of<IMediaFileService>(x => x.GetFilesWithBasePath(root, null) == paths &&
                x.GetFilesWithBasePath(root) == paths);
            var mover = new BookFileMovingService(null, null,
                Mock.Of<IBuildFileNames>(x => x.BuildBookFileName(author, null, It.IsAny<BookFile>(), null, null) == "Example Book"),
                pathBuilder, null, null, null, disk, null, null, null, null, null, null, LogManager.GetCurrentClassLogger(), media);
            // The destination check is exercised through the normal import preview.
            var bookFile = new BookFile { Quality = new QualityModel(quality) };
            var local = new LocalBook { AudiobookShelfRoot = routed ? root : null, Author = author, Path = ebook ? "Incoming.epub" : "Incoming.m4b" };

            if (tracked)
            {
                Assert.Throws<RootFolderNotFoundException>(() => mover.GetImportDestinationPath(bookFile, local));
            }
            else
            {
                Assert.That(mover.GetImportDestinationPath(bookFile, local), Is.EqualTo(Path.Combine(authorFolder, "Example Book.m4b")));
            }
        }
        [Test]
        public void tracked_shelf_presence_uses_a_range_seek_on_sqlite()
        {
            using var connection = new SqliteConnection("Data Source=:memory:");
            connection.Open();
            connection.Execute("""
                CREATE TABLE "BookFiles" ("Path" TEXT);
                CREATE UNIQUE INDEX "IX_BookFiles_Path_Unique" ON "BookFiles" ("Path" COLLATE BINARY);
                INSERT INTO "BookFiles" VALUES ('/Shelf%_/Book.m4b'), ('/Shelf%_extra/Other.m4b');
                """);
            var bounds = new { lower = "/Shelf%_/", upper = "/Shelf%_0" };

            var detail = connection.QuerySingle<PlanRow>("EXPLAIN QUERY PLAN " + MediaFileRepository.TrackedPathRangeSql, bounds).Detail;

            Assert.That(detail, Does.Contain("SEARCH").And.Contain("IX_BookFiles_Path_Unique"));
            Assert.That(connection.ExecuteScalar<int?>(MediaFileRepository.TrackedPathRangeSql, bounds), Is.EqualTo(1));
            connection.Execute("DELETE FROM BookFiles WHERE Path = '/Shelf%_/Book.m4b'");
            Assert.That(connection.ExecuteScalar<int?>(MediaFileRepository.TrackedPathRangeSql, bounds), Is.Null);
        }

        [Test]
        public void postgres_range_overrides_a_non_binary_path_collation()
        {
            using var connection = new SqliteConnection("Data Source=:memory:");
            connection.Open();
            connection.CreateCollation("reverse", (left, right) => string.CompareOrdinal(right, left));
            connection.CreateCollation("C", string.CompareOrdinal);
            connection.Execute("""
                CREATE TABLE "BookFiles" ("Path" TEXT COLLATE "reverse");
                INSERT INTO "BookFiles" VALUES ('/Shelf/Book.m4b'), ('/Shelf-other/Other.m4b');
                """);
            var bounds = new { lower = "/Shelf/", upper = "/Shelf0" };
            var sql = MediaFileRepository.GetTrackedPathRangeSql(DatabaseType.PostgreSQL);

            Assert.That(connection.ExecuteScalar<int?>(sql, bounds), Is.EqualTo(1));
            connection.Execute("DELETE FROM BookFiles WHERE Path = '/Shelf/Book.m4b'");
            Assert.That(connection.ExecuteScalar<int?>(sql, bounds), Is.Null);
        }

        private sealed class PlanRow
        {
            public string Detail { get; set; }
        }
    }
}
