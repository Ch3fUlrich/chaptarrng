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
        [TestCase("gekuerzt")]
        [TestCase("Hörspiel")]
        [TestCase("hoerspiel")]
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
        [TestCase("Band")]
        [TestCase("Folge")]
        [TestCase("Teil")]
        public void should_reject_a_numbered_german_volume_for_a_bare_title(string marker)
        {
            var author = new Author { Name = "Example Writer" };
            var book = new Book { Title = "Silo", Author = author };

            var result = ReleaseTitleMatchScorer.FindBestMatch($"Example Writer Silo {marker} 2 M4B", author.Name, new[] { book });

            Assert.That(result?.IsMatch, Is.Not.True);
        }
    }
}
