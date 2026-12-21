using System.Collections.Generic;
using System.Linq;
using Chaptarr.Api.V1.Config;
using Microsoft.AspNetCore.Mvc;
using Moq;
using NLog;
using NUnit.Framework;
using NzbDrone.Core.Configuration;
using NzbDrone.Core.Messaging.Events;

namespace Chaptarr.Core.Test.Api
{
    [TestFixture]
    public class WantedVersionsConfigControllerFixture
    {
        [Test]
        public void should_persist_and_clear_wanted_versions_settings()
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
            var controller = new WantedVersionsConfigController(config);

            Assert.That(controller.GetConfig().WantedVersionsFanOutOnMonitor, Is.False);

            var save = controller.SaveConfig(new WantedVersionsConfigResource
            {
                WantedVersionLanguages = "deu,eng",
                WantedVersionEbookFormats = "epub",
                WantedVersionAudiobookFormats = "m4b",
                WantedVersionsFanOutOnMonitor = true
            });
            Assert.That(save.Result, Is.InstanceOf<AcceptedResult>());

            var persisted = controller.GetConfig();
            Assert.Multiple(() =>
            {
                Assert.That(persisted.WantedVersionLanguages, Is.EqualTo("deu,eng"));
                Assert.That(persisted.WantedVersionEbookFormats, Is.EqualTo("epub"));
                Assert.That(persisted.WantedVersionAudiobookFormats, Is.EqualTo("m4b"));
                Assert.That(persisted.WantedVersionsFanOutOnMonitor, Is.True);
            });

            persisted.WantedVersionLanguages = string.Empty;
            persisted.WantedVersionEbookFormats = string.Empty;
            persisted.WantedVersionAudiobookFormats = string.Empty;
            persisted.WantedVersionsFanOutOnMonitor = false;
            controller.SaveConfig(persisted);

            var cleared = controller.GetConfig();
            Assert.Multiple(() =>
            {
                Assert.That(cleared.WantedVersionLanguages, Is.Empty);
                Assert.That(cleared.WantedVersionEbookFormats, Is.Empty);
                Assert.That(cleared.WantedVersionAudiobookFormats, Is.Empty);
                Assert.That(cleared.WantedVersionsFanOutOnMonitor, Is.False);
            });
        }
    }
}
