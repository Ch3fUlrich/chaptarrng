using System;
using System.Collections.Generic;
using NLog;
using NUnit.Framework;
using NzbDrone.Core.Books;
using NzbDrone.Core.DecisionEngine.Specifications;
using NzbDrone.Core.IndexerSearch.Definitions;
using NzbDrone.Core.Parser;
using NzbDrone.Core.Parser.Model;

namespace Chaptarr.Core.Test.DecisionEngine
{
    [TestFixture]
    public class SeriesAsAuthorTitleMatchFixture
    {
        [TestCase("Fritzi Funkelwald-Folge 1 Hexen am Laternenweg-16BIT-44-KHZ-WEB-FLAC-2017-KLANGTEAM", "Fritzi Funkelwald", true, null)]
        [TestCase("Fritzi Funkelwald-Folge 1 Hexen am Laternenweg-16BIT-44-KHZ-WEB-FLAC-1980-KLANGTEAM", "Fritzi Funkelwald", true, null)]
        [TestCase("Fritzi Funkelwald - 001 - Fritzi Hexen am Laternenweg", "", true, null)]
        [TestCase("Lena Silberborn-Hexen am Laternenweg - Hexenchronik, Band 1 (Ungekuerzt)-16BIT-44-KHZ-WEB-FLAC-2020-KLANGTEAM", "Lena Silberborn", false, "Title/Author mismatch")]
        [TestCase("Lena Silberborn - Hexenchronik - Hexen am Laternenweg Band 1 Ungekuerzt-Audiobook-WEB-DE-2020-KLANGWERK", "Lena Silberborn", false, null)]
        [TestCase("Lena Silberborn - Hexenchronik 01 - Hexen am Laternenweg", "", false, null)]
        [TestCase("Lena Silberborn - Hexenchronik - Band 01 - Hexen am Laternenweg", "", false, null)]
        public void should_evaluate_series_as_author_or_leading_series_episode(
            string releaseTitle,
            string releaseAuthor,
            bool expectedAccepted,
            string expectedReason)
        {
            var criteria = CreateCriteria();

            var release = new ReleaseInfo
            {
                Title = releaseTitle,
                Author = releaseAuthor,
                PublishDate = DateTime.UtcNow
            };

            var remoteBook = new RemoteBook
            {
                Release = release
            };

            var logger = LogManager.GetCurrentClassLogger();
            var spec = new ReleaseTitleMatchSpecification(logger);

            var decision = spec.IsSatisfiedBy(remoteBook, criteria);

            Assert.That(decision.Accepted, Is.EqualTo(expectedAccepted), decision.Reason);

            if (expectedReason != null)
            {
                Assert.That(decision.Reason, Is.EqualTo(expectedReason));
            }
        }

        [TestCase("The Clockmaker", "The Clockmaker - 001 - Hexen am Laternenweg", true)]
        [TestCase("Letters of a Lost Cartographer", "Letters of a Lost Cartographer - 001 - Hexen am Laternenweg", true)]
        [TestCase("Hafenstation 5", "Hafenstation 5 - 001 - Hexen am Laternenweg", true)]
        // a series name with its own trailing number plus a bare title is still the series-prefixed title, not an episode mismatch
        [TestCase("Hafenstation 5", "Hafenstation 5 - Hexen am Laternenweg", true)]
        public void leading_series_episode_uses_raw_series_tokens(string seriesName, string releaseTitle, bool expectedAccepted)
        {
            var targetBook = new Book { Title = "Hexen am Laternenweg", SeriesName = seriesName, SeriesPosition = "1", MediaType = BookMediaType.Audiobook };
            var criteria = new BookSearchCriteria
            {
                Author = new Author { Name = "Mira Tannfeld" },
                Books = new List<Book> { targetBook },
                InteractiveSearch = true
            };
            var remoteBook = new RemoteBook { Release = new ReleaseInfo { Title = releaseTitle, Author = "", PublishDate = DateTime.UtcNow } };

            var decision = new ReleaseTitleMatchSpecification(LogManager.GetCurrentClassLogger()).IsSatisfiedBy(remoteBook, criteria);

            Assert.That(decision.Accepted, Is.EqualTo(expectedAccepted), decision.Reason);
        }

        [Test]
        public void should_treat_series_author_as_positive_identity_evidence()
        {
            var expectedAuthor = new Author { Name = "Mira Tannfeld" };
            var targetBook = new Book
            {
                Title = "Hexen am Laternenweg",
                SeriesName = "Fritzi Funkelwald",
                SeriesPosition = "1",
                MediaType = BookMediaType.Audiobook
            };

            var release = new ReleaseInfo
            {
                Title = "Fritzi Funkelwald-Folge 1 Hexen am Laternenweg-16BIT-44-KHZ-WEB-FLAC-2017-KLANGTEAM",
                Author = "Fritzi Funkelwald",
                PublishDate = DateTime.UtcNow
            };

            var titleMatch = new TitleMatchResult();

            var evidence = ReleaseIdentityEvidence.Analyze(release, expectedAuthor, targetBook, titleMatch);

            Assert.That(evidence.HasPositiveIdentityEvidence, Is.True);
            Assert.That(evidence.HasStructuredAuthorMismatch, Is.False);
        }

        private static BookSearchCriteria CreateCriteria()
        {
            var targetBook = new Book
            {
                Title = "Hexen am Laternenweg",
                SeriesName = "Fritzi Funkelwald",
                SeriesPosition = "1",
                MediaType = BookMediaType.Audiobook
            };

            return new BookSearchCriteria
            {
                Author = new Author { Name = "Mira Tannfeld" },
                Books = new List<Book> { targetBook },
                InteractiveSearch = true
            };
        }
    }
}
