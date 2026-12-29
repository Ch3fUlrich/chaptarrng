using Moq;
using NLog;
using NUnit.Framework;
using NzbDrone.Common.Cache;
using NzbDrone.Common.EnvironmentInfo;
using NzbDrone.Core.Configuration;
using NzbDrone.Core.Localization;
using System;

namespace Chaptarr.Core.Test.Localization
{
    [TestFixture]
    public class FirstRunLanguageFixture
    {
        private static LocalizationService Subject()
        {
            var folders = new Mock<IAppFolderInfo>();
            folders.SetupGet(info => info.StartUpFolder).Returns(AppContext.BaseDirectory);

            return new LocalizationService(Mock.Of<IConfigService>(), folders.Object, new CacheManager(), LogManager.GetCurrentClassLogger());
        }

        [TestCase("de-AT,de;q=0.9,en;q=0.8", "de")]
        [TestCase("en;q=0.2,fr-CA;q=0.9", "fr-CA")]
        [TestCase("zh-TW", "zh-Hant")]
        [TestCase("zh-CN", "zh-Hans")]
        [TestCase("no", "nb")]
        [TestCase("xx,ja;q=0.5", "ja")]
        public void should_match_the_browser_language(string header, string expected)
        {
            var subject = Subject();
            var id = subject.MatchBrowserLanguage(header);

            Assert.That(id, Is.Not.Null);
            Assert.That(subject.GetLocale(id.Value), Is.EqualTo(expected));
        }

        [TestCase(null)]
        [TestCase("")]
        [TestCase("*")]
        [TestCase("xx-YY")]
        public void should_not_guess_without_a_known_language(string header)
        {
            Assert.That(Subject().MatchBrowserLanguage(header), Is.Null);
        }
    }
}
