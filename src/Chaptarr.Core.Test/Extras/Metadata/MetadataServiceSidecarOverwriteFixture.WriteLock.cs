using System.Collections.Generic;
using NUnit.Framework;
using NzbDrone.Core;
using NzbDrone.Core.Extras.Metadata;
using NzbDrone.Core.Extras.Metadata.Files;

namespace Chaptarr.Core.Test.Extras.Metadata
{
    public partial class MetadataServiceSidecarOverwriteFixture
    {
        [TestCase(true)]
        [TestCase(false)]
        public void should_update_existing_tracked_book_metadata_when_file_still_matches_previous_hash(bool allowLibraryChanges)
        {
            var disk = new TestDisk();
            disk.TextFiles["/library/A Author/A Book/metadata.json"] = "old";
            var subject = CreateSubject(disk, allowLibraryChanges: allowLibraryChanges);
            var consumer = new TestMetadataConsumer
            {
                Metadata = new MetadataFileResult("A Book/metadata.json", "new", overwriteExisting: true)
            };
            var existingMetadataFiles = new List<MetadataFile>
            {
                new MetadataFile
                {
                    Id = 51,
                    AuthorId = 10,
                    BookId = 20,
                    BookFileId = 40,
                    Consumer = consumer.GetType().Name,
                    Type = MetadataType.BookMetadata,
                    RelativePath = "A Book/metadata.json",
                    Hash = "old".SHA256Hash()
                }
            };

            var result = InvokeProcessBookMetadata(subject, consumer, BuildAuthor(), BuildBookFile(), existingMetadataFiles);

            if (!allowLibraryChanges)
            {
                Assert.That(result, Is.Null);
                Assert.That(disk.TextFiles["/library/A Author/A Book/metadata.json"], Is.EqualTo("old"));
                return;
            }

            Assert.Multiple(() =>
            {
                Assert.That(result, Is.Not.Null);
                Assert.That(result.Hash, Is.EqualTo("new".SHA256Hash()));
                Assert.That(disk.TextFiles["/library/A Author/A Book/metadata.json"], Is.EqualTo("new"));
                Assert.That(disk.DeletedMetadataIds, Is.Empty);
            });
        }
    }
}
