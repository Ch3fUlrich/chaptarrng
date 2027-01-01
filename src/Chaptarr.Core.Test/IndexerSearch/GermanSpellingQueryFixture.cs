using NUnit.Framework;
using NzbDrone.Core.Books;
using NzbDrone.Core.IndexerSearch.Definitions;

namespace Chaptarr.Core.Test.IndexerSearch
{
    [TestFixture]
    public class GermanSpellingQueryFixture
    {
        [TestCase("Straße", "Strasse")]
        [TestCase("STRAẞE", "STRASSE")]
        [TestCase("Ärger", "Aerger")]
        [TestCase("Öffnung", "Oeffnung")]
        [TestCase("Über", "Ueber")]
        [TestCase("Die Küchenhändler", "Die+Kuechenhaendler")]
        [TestCase("Ku\u0308che", "Kueche")]
        [TestCase("Löwe & Café", "Loewe+Cafe")]
        public void should_spell_german_letters_the_way_release_names_do(string title, string expected)
        {
            Assert.That(SearchCriteriaBase.GetTransliteratedQueryTitle(title), Is.EqualTo(expected));
        }

        [TestCase(null)]
        [TestCase("")]
        [TestCase("   ")]
        [TestCase("1984")]
        [TestCase("The Great Gatsby")]
        [TestCase("Les Misérables")]
        public void should_have_no_second_spelling_without_german_letters(string title)
        {
            Assert.That(SearchCriteriaBase.GetTransliteratedQueryTitle(title), Is.Null);
        }

        [Test]
        public void should_leave_the_accent_stripped_queries_as_they_are()
        {
            var criteria = new BookSearchCriteria
            {
                Author = new Author { Name = "Jörg Müller" },
                BookTitle = "Die Küchenhändler"
            };

            Assert.Multiple(() =>
            {
                Assert.That(criteria.AuthorQuery, Is.EqualTo("Jorg+Muller"));
                Assert.That(criteria.AuthorQueryTransliterated, Is.EqualTo("Joerg+Mueller"));
                Assert.That(criteria.BookQuery, Is.EqualTo("Die+Kuchenhandler"));
                Assert.That(criteria.BookQueryTransliterated, Is.EqualTo("Die+Kuechenhaendler"));
            });
        }
    }
}
