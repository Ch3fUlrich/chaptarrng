using Chaptarr.Api.V1.Config;
using Moq;
using NUnit.Framework;
using NzbDrone.Core.Configuration;

namespace Chaptarr.Core.Test.Api
{
    [TestFixture]
    public class AudiobookShelfRoutingConfigFixture
    {
        [TestCase("[", "", "1,2", false)]
        [TestCase("", "(", "1,2", false)]
        [TestCase("children", "", "2,old", false)]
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
