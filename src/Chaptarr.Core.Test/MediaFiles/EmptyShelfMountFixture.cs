using System.Collections.Generic;
using System.IO;
using Moq;
using NLog;
using NUnit.Framework;
using NzbDrone.Common.Disk;
using NzbDrone.Core.Books;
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
        [TestCase(true)]
        [TestCase(false)]
        public void only_a_new_empty_shelf_can_accept_imports(bool tracked)
        {
            var root = Path.GetFullPath("Example Shelf");
            var authorFolder = Path.Combine(root, "Example Writer");
            var disk = Mock.Of<IDiskProvider>(x => x.FolderExists(root) && x.FolderEmpty(root));
            var author = new Author { AudiobookRootFolderPath = root, AudiobookPath = authorFolder };
            var pathBuilder = Mock.Of<IBuildAuthorPaths>(x =>
                x.BuildPathForQuality(author, Quality.M4B, false) == authorFolder);
            var paths = tracked ? new List<BookFile> { new() { Path = Path.Combine(authorFolder, "Old.m4b"), EditionId = 7 } } : new List<BookFile>();
            var media = Mock.Of<IMediaFileService>(x => x.GetFilesWithBasePath(root, null) == paths &&
                x.GetFilesWithBasePath(root) == paths);
            var mover = new BookFileMovingService(null, null,
                Mock.Of<IBuildFileNames>(x => x.BuildBookFileName(author, null, It.IsAny<BookFile>(), null, null) == "Example Book"),
                pathBuilder, null, null, null, disk, null, null, null, null, null, null, LogManager.GetCurrentClassLogger(), media);
            // The destination check is exercised through the normal import preview.
            var bookFile = new BookFile { Quality = new QualityModel(Quality.M4B) };
            var local = new LocalBook { AudiobookShelfRoot = root, Author = author, Path = "Incoming.m4b" };

            if (tracked)
            {
                Assert.Throws<RootFolderNotFoundException>(() => mover.GetImportDestinationPath(bookFile, local));
            }
            else
            {
                Assert.That(mover.GetImportDestinationPath(bookFile, local), Is.EqualTo(Path.Combine(authorFolder, "Example Book.m4b")));
            }
        }
    }
}
