using System;
using System.Linq;
using Chaptarr.Api.V1.BookFiles;
using Dapper;
using Moq;
using NLog;
using NLog.Config;
using NLog.Targets;
using NUnit.Framework;
using NzbDrone.Core.Books;
using NzbDrone.Core.MediaFiles;
using NzbDrone.Core.Messaging.Events;

namespace Chaptarr.Core.Test.MediaFiles
{
    [TestFixture]
    public class UnreadableBookFileProvenanceFixture : BookFileProvenanceFixtureBase
    {
        [TestCase("author")]
        [TestCase("authorMedia")]
        [TestCase("book")]
        [TestCase("fileIds")]
        [TestCase("unmapped")]
        [TestCase("unmappedMedia")]
        [NonParallelizable]
        public void file_lists_should_keep_rows_with_unreadable_provenance(string list)
        {
            Seed(2);
            const string unreadable = "synthetic legacy provenance text";
            _connection.Execute("UPDATE BookFiles SET MatchProvenance = @unreadable WHERE Id = 1", new { unreadable });
            if (list is "unmapped" or "unmappedMedia")
            {
                _connection.Execute("UPDATE BookFiles SET EditionId = 0");
            }

            var originalConfiguration = LogManager.Configuration;
            var messages = new MemoryTarget { Layout = "${level}|${message}" };
            var configuration = new LoggingConfiguration();
            configuration.AddRule(LogLevel.Warn, LogLevel.Fatal, messages, "*MatchProvenanceConverter");
            try
            {
                LogManager.Configuration = configuration;
                var logger = LogManager.GetCurrentClassLogger();
                var files = new MediaFileService(_repository, Mock.Of<IEventAggregator>(), null, logger);
                var authors = new Mock<IAuthorService>();
                authors.Setup(service => service.GetAuthor(1)).Returns(new Author { Id = 1 });
                var books = new Mock<IBookService>();
                books.Setup(service => service.GetBook(1)).Returns(new Book { Id = 1, AuthorId = 1, MediaType = BookMediaType.Audiobook });
                var controller = new BookFileController(null, files, null, null, authors.Object, books.Object, null, null, logger);

                var resources = list switch
                {
                    "author" => controller.GetBookFiles(1, null, null, null),
                    "authorMedia" => controller.GetBookFiles(1, null, null, null, "audiobook"),
                    "book" => controller.GetBookFiles(null, null, new() { 1 }, null, "audiobook"),
                    "fileIds" => controller.GetBookFiles(null, new() { 1, 2 }, null, null),
                    "unmapped" => controller.GetBookFiles(null, null, null, true),
                    "unmappedMedia" => controller.GetBookFiles(null, null, null, true, "audiobook"),
                    _ => throw new ArgumentOutOfRangeException(nameof(list))
                };

                Assert.That(resources.Select(resource => resource.Id), Is.EquivalentTo(new[] { 1, 2 }));
                Assert.That(resources.Single(resource => resource.Id == 1).MatchProvenance, Is.Null);
                Assert.That(resources.Single(resource => resource.Id == 2).MatchProvenance?.Summary, Is.EqualTo(new string('x', 6000)));
                Assert.That(messages.Logs, Is.EqualTo(new[] { "Warn|Unreadable book file match provenance; treating it as unknown." }));
            }
            finally
            {
                LogManager.Configuration = originalConfiguration;
            }
        }

        [Test]
        public void updating_a_file_with_unreadable_provenance_should_preserve_the_original_text()
        {
            Seed(1);
            const string unreadable = "{\"supportingSignals\":\"legacy-format\"}";
            _connection.Execute("UPDATE BookFiles SET MatchProvenance = @unreadable", new { unreadable });
            var file = _repository.Get(1);
            Assert.That(file.MatchProvenance, Is.Null);
            Assert.That(file.MatchProvenanceLoaded, Is.False);

            file.Size = 456;
            _repository.Update(file);

            Assert.That(_connection.QuerySingle<string>("SELECT MatchProvenance FROM BookFiles"), Is.EqualTo(unreadable));
            Assert.That(_connection.QuerySingle<long>("SELECT Size FROM BookFiles"), Is.EqualTo(456));
        }
    }
}
