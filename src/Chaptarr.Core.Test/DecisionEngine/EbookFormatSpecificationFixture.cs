using NLog;
using NUnit.Framework;
using NzbDrone.Core.Books;
using NzbDrone.Core.DecisionEngine.Specifications;
using NzbDrone.Core.Parser.Model;
using NzbDrone.Core.Qualities;

namespace Chaptarr.Core.Test.DecisionEngine
{
    [TestFixture]
    public class EbookFormatSpecificationFixture
    {
        [TestCase(5)]
        [TestCase(6)]
        [TestCase(7)]
        public void should_apply_the_ebook_profile_requirement_to_comic_formats(int qualityId)
        {
            var subject = new EbookFormatSpecification(LogManager.GetCurrentClassLogger());
            var author = new Author { AudiobookQualityProfileId = 1 };
            var book = new RemoteBook
            {
                Author = author,
                ParsedBookInfo = new ParsedBookInfo { Quality = new QualityModel(Quality.FindById(qualityId)) }
            };

            var withoutEbookProfile = subject.IsSatisfiedBy(book, null);
            author.EbookQualityProfileId = 2;
            var withEbookProfile = subject.IsSatisfiedBy(book, null);

            Assert.Multiple(() =>
            {
                Assert.That(withoutEbookProfile.Accepted, Is.False);
                Assert.That(withoutEbookProfile.CanBypass, Is.True);
                Assert.That(withEbookProfile.Accepted, Is.True);
            });
        }
    }
}
