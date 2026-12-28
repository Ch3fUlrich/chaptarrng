using NUnit.Framework;
using NzbDrone.Core.Books;
using NzbDrone.Core.Parser;

namespace Chaptarr.Core.Test.Parser
{
    [TestFixture]
    public class GermanShortTitleFixture
    {
        [TestCase("German")]
        [TestCase("Deutsch")]
        [TestCase("Hörbuch")]
        [TestCase("Hoerbuch")]
        [TestCase("ungekürzt")]
        [TestCase("ungekuerzt")]
        [TestCase("gekürzt")]
        [TestCase("Hörspiel")]
        [TestCase("Folge")]
        [TestCase("Band")]
        [TestCase("Teil")]
        public void should_allow_german_metadata_on_either_side_of_a_single_word_title(string metadata)
        {
            var author = new Author { Name = "Example Writer" };
            var book = new Book { Title = "Nebelkrone", Author = author };

            foreach (var release in new[] { $"{metadata} Nebelkrone Example Writer M4B", $"Example Writer Nebelkrone {metadata} M4B" })
            {
                var result = ReleaseTitleMatchScorer.FindBestMatch(release, author.Name, new[] { book });
                Assert.That(result?.IsMatch, Is.True, release);
            }
        }
    }
}
