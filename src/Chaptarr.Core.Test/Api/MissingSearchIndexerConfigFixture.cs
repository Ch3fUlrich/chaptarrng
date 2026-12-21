using System.Collections.Generic;
using System.Linq;
using Chaptarr.Api.V1.Config;
using Moq;
using NLog;
using NUnit.Framework;
using NzbDrone.Core.Configuration;
using NzbDrone.Core.Messaging.Events;

namespace Chaptarr.Core.Test.Api
{
    [TestFixture]
    public class MissingSearchIndexerConfigFixture
    {
        [Test]
        public void reads_defaults_and_preserves_saved_limits_when_an_older_client_omits_them()
        {
            var stored = new Dictionary<string, Config>();
            var repository = new Mock<IConfigRepository>();
            repository.Setup(repo => repo.All()).Returns(() => stored.Values.ToList());
            repository.Setup(repo => repo.Upsert(It.IsAny<string>(), It.IsAny<string>())).Returns((string key, string value) =>
            {
                var item = new Config { Key = key, Value = value };
                stored[key] = item;
                return item;
            });

            var config = new ConfigService(repository.Object, Mock.Of<IEventAggregator>(), null, LogManager.GetCurrentClassLogger());
            var controller = new IndexerConfigController(config);
            var defaults = controller.GetConfig();
            Assert.Multiple(() =>
            {
                Assert.That(defaults.MissingSearchMaxRows, Is.EqualTo(50));
                Assert.That(defaults.MissingSearchCooldownHours, Is.EqualTo(24));
                Assert.That(defaults.MissingSearchMaxAttempts, Is.EqualTo(5));
            });

            controller.SaveConfig(new IndexerConfigResource
            {
                MissingBookSearchInterval = 60,
                MissingSearchMaxRows = 10,
                MissingSearchCooldownHours = 2,
                MissingSearchMaxAttempts = 0
            });
            controller.SaveConfig(new IndexerConfigResource { MissingBookSearchInterval = 120 });

            var saved = controller.GetConfig();
            Assert.Multiple(() =>
            {
                Assert.That(saved.MissingBookSearchInterval, Is.EqualTo(120));
                Assert.That(saved.MissingSearchMaxRows, Is.EqualTo(10));
                Assert.That(saved.MissingSearchCooldownHours, Is.EqualTo(2));
                Assert.That(saved.MissingSearchMaxAttempts, Is.Zero);
            });
        }
    }
}
