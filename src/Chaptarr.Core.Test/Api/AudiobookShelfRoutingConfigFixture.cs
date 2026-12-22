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
    public class AudiobookShelfRoutingConfigFixture
    {
        [TestCase("[", "", "1,2", false)]
        [TestCase("", "(", "1,2", false)]
        [TestCase("children", "", "2,old", false)]
        [TestCase("", "", "0", false)]
        [TestCase("", "", "-1", false)]
        [TestCase("", "", "1,", false)]
        [TestCase("children", "junior", "2, 4", true)]
        [TestCase("", "", "", true)]
        public void validates_operator_patterns_and_shelf_ids(string genre, string title, string ids, bool valid)
        {
            var controller = new TestController();
            Assert.That(controller.IsValid(new AudiobookShelfRoutingConfigResource
            {
                AudiobookShelfRoutingMode = AudiobookShelfRoutingMode.Enforce,
                AudiobookShelfKidsGenrePattern = genre,
                AudiobookShelfKidsTitlePattern = title,
                AudiobookShelfRootFolderIds = ids
            }), Is.EqualTo(valid));
        }

        [Test]
        public void saves_and_reads_back_empty_routing_settings()
        {
            var stored = new Dictionary<string, Config>();
            var repository = new Mock<IConfigRepository>();
            repository.Setup(repo => repo.All()).Returns(() => stored.Values.ToList());
            repository.Setup(repo => repo.Upsert(It.IsAny<string>(), It.IsAny<string>()))
                .Returns((string key, string value) => stored[key] = new Config { Key = key, Value = value });
            var config = new ConfigService(repository.Object, Mock.Of<IEventAggregator>(), null, LogManager.GetCurrentClassLogger());
            var controller = new AudiobookShelfRoutingConfigController(config);

            Assert.That(config.AudiobookShelfGermanTag, Is.Not.Empty);
            var save = controller.SaveConfig(new AudiobookShelfRoutingConfigResource
            {
                AudiobookShelfRoutingMode = AudiobookShelfRoutingMode.LogOnly,
                AudiobookShelfKidsGenrePattern = "",
                AudiobookShelfGermanTag = "",
                AudiobookShelfKidsTag = ""
            });

            foreach (var resource in new[] { (AudiobookShelfRoutingConfigResource)((AcceptedResult)save.Result).Value, controller.GetConfig() })
            {
                Assert.That(new[] { resource.AudiobookShelfKidsGenrePattern, resource.AudiobookShelfGermanTag, resource.AudiobookShelfKidsTag },
                    Is.EqualTo(new[] { "", "", "" }));
            }
        }

        [TestCase("typo")]
        [TestCase("99")]
        public void invalid_stored_mode_defaults_to_off(string value)
        {
            var repository = Mock.Of<IConfigRepository>(repo => repo.All() == new List<Config>
            {
                new() { Key = "audiobookshelfroutingmode", Value = value }
            });
            var config = new ConfigService(repository, null, null, LogManager.GetCurrentClassLogger());
            Assert.That(config.AudiobookShelfRoutingMode, Is.EqualTo(AudiobookShelfRoutingMode.Off));
        }

        private sealed class TestController : AudiobookShelfRoutingConfigController
        {
            public TestController()
                : base(Mock.Of<IConfigService>())
            {
            }

            public bool IsValid(AudiobookShelfRoutingConfigResource resource) => SharedValidator.Validate(resource).IsValid;
        }
    }
}
