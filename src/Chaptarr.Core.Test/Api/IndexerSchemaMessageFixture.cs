using Chaptarr.Api.V1.Indexers;
using NzbDrone.Common.Serializer;
using NzbDrone.Core.ThingiProvider;
using NUnit.Framework;

namespace Chaptarr.Core.Test.Api
{
    [TestFixture]
    public class IndexerSchemaMessageFixture
    {
        [Test]
        public void should_accept_the_provider_message_posted_back_by_the_indexer_editor()
        {
            const string json = """
                {"implementation":"DirectDownloadIndexer","message":{"message":"Ebooks only","type":"info","messageId":"example","messageParameters":{"count":1}}}
                """;
            var message = STJson.Deserialize<IndexerResource>(json).Message;

            Assert.That(message.Message, Is.EqualTo("Ebooks only"));
            Assert.That(message.Type, Is.EqualTo(ProviderMessageType.Info));
            Assert.That(message.MessageId, Is.EqualTo("example"));
            Assert.That(message.MessageParameters, Is.Not.Null);
        }
    }
}
