using System.IO;
using System.Linq;
using NUnit.Framework;
using NzbDrone.Core.MediaFiles;
using NzbDrone.Core.MediaFiles.BookImport;
using NzbDrone.Core.Qualities;

namespace Chaptarr.Core.Test.MediaFiles
{
    public partial class ImportApprovedBooksAdditionalCopyFixture
    {
        [TestCase(false, false, true)]
        [TestCase(false, true, false)]
        [TestCase(true, true, false)]
        public void a_missing_author_folder_holds_import_only_if_all_the_authors_files_are_missing(
            bool authorFolderExists, bool otherFileExists, bool expectHold)
        {
            var temp = Directory.CreateTempSubdirectory("example-shelf-retry-").FullName;
            try
            {
                var source = Directory.CreateDirectory(Path.Combine(temp, "download")).FullName;
                var shelf = Directory.CreateDirectory(Path.Combine(temp, "shelf")).FullName;
                var otherFolder = Directory.CreateDirectory(Path.Combine(shelf, "another folder")).FullName;
                var (author, book, edition) = ExampleRetryBook(shelf);
                if (authorFolderExists)
                {
                    Directory.CreateDirectory(author.AudiobookPath);
                }

                var media = new StubMediaFileService();
                media.Add(new BookFile
                {
                    Path = Path.Combine(author.AudiobookPath, "missing.mp3"),
                    Edition = edition,
                    EditionId = edition.Id,
                    Quality = new QualityModel(Quality.MP3)
                });

                if (otherFileExists)
                {
                    var otherPath = Path.Combine(authorFolderExists ? author.AudiobookPath : otherFolder, "present.mp3");
                    File.WriteAllText(otherPath, "example sibling");
                    var (_, sibling, siblingEdition) = ExampleRetryBook(shelf);
                    sibling.Id++;
                    sibling.Author = author;
                    siblingEdition.BookId = sibling.Id;
                    siblingEdition.Id++;
                    media.Add(new BookFile { Path = otherPath, Edition = siblingEdition, EditionId = siblingEdition.Id });
                }

                var mover = ExampleRetryMover(shelf);
                var importer = ExampleRetryImporter(book, edition, media, mover, CreateDiskProviderProxy(), ExampleImportRoot(shelf));
                var decision = MultiPartDecisions(source, author, book, edition, 1).Single();
                decision.Item.Size = new FileInfo(decision.Item.Path).Length;
                decision.Item.Modified = File.GetLastWriteTimeUtc(decision.Item.Path);
                var result = importer.Import(new() { decision }, replaceExisting: true, importMode: ImportMode.Copy).Single();

                if (expectHold)
                {
                    Assert.That(result.Result, Is.EqualTo(ImportResultType.Rejected));
                    Assert.That(result.Errors.Single(), Does.Contain(author.AudiobookPath).And.Contain("shelf"));
                    Assert.That(mover.CopyCalls, Is.Zero);
                }
                else
                {
                    Assert.That(result.Result, Is.EqualTo(ImportResultType.Imported));
                    Assert.That(mover.CopyCalls, Is.EqualTo(1));
                }
            }
            finally
            {
                Directory.Delete(temp, recursive: true);
            }
        }
    }
}
