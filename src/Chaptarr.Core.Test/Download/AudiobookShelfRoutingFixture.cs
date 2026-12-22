using System.Collections.Generic;
using System.IO;
using Moq;
using NLog;
using NUnit.Framework;
using NzbDrone.Core.Books;
using NzbDrone.Core.Configuration;
using NzbDrone.Core.Download;
using NzbDrone.Core.Indexers;
using NzbDrone.Core.MediaFiles;
using NzbDrone.Core.Parser.Model;
using NzbDrone.Core.RootFolders;
using NzbDrone.Core.Tags;

namespace Chaptarr.Core.Test.Download
{
    [TestFixture]
    public class AudiobookShelfRoutingFixture
    {
        private readonly RootFolder _english = new() { Id = 1, Path = Path.GetFullPath("English Adult") };
        private readonly RootFolder _german = new() { Id = 2, Path = Path.GetFullPath("German Adult"), DefaultTags = new() { 2 } };
        private readonly RootFolder _kids = new() { Id = 3, Path = Path.GetFullPath("English Kids"), DefaultTags = new() { 3 } };
        private readonly RootFolder _germanKids = new() { Id = 4, Path = Path.GetFullPath("German Kids"), DefaultTags = new() { 2, 3 } };

        [TestCase("de", "de")]
        [TestCase("deu", "de")]
        [TestCase("ger", "de")]
        [TestCase("German", "de")]
        [TestCase("Deutsch", "de")]
        [TestCase("en", "en")]
        [TestCase("eng", "en")]
        [TestCase(" English ", "en")]
        [TestCase("fre", "?")]
        public void wanted_row_language_wins_and_is_normalized(string language, string expected)
        {
            var book = new Book { TitleSlug = Book.BuildWantedSlug("starfall", BookMediaType.Audiobook, language, 1),
                LanguageCode = language, AddOptions = new AddBookOptions { AddType = BookAddType.Manual } };
            var decision = Routing().Decide(book, new Edition { Language = "en" }, new Author(), new[] { "eng" }, null);
            Assert.That((decision.Language, decision.Audience, decision.Source), Is.EqualTo((expected, "adult", "wanted-version")));
            Assert.That(decision.UndecidedReason, Is.EqualTo(expected == "?" ? "language" : null));
        }

        [TestCase("eng", "deu", "de", "en", "edition")]
        [TestCase(null, "deu", "eng", "de", "release")]
        [TestCase(null, null, "eng", "en", "metadata")]
        [TestCase(null, null, null, "?", "unknown")]
        public void ordinary_row_uses_edition_then_release_then_metadata(string edition, string release, string metadata, string language, string source)
        {
            var decision = Routing().Decide(new Book { LanguageCode = metadata }, new Edition { Language = edition },
                new Author(), release == null ? null : new[] { release }, null);
            Assert.That((decision.Language, decision.Source), Is.EqualTo((language, source)));
        }

        [TestCase(true, null, null, null, true)]
        [TestCase(false, "Juvenile Fiction", null, null, true)]
        [TestCase(false, "Kinder- und Jugend", null, null, true)]
        [TestCase(false, null, "Junior", null, true)]
        [TestCase(false, null, null, "Junior Patrol", true)]
        [TestCase(false, "Childrenswear", null, "Patrol", false)]
        public void audience_uses_author_genre_title_and_series(bool tagged, string genre, string title, string series, bool kids)
        {
            var book = new Book { LanguageCode = "en", Genres = new() { genre }, Title = title, SeriesName = series };
            var author = new Author { Tags = tagged ? new() { 3 } : new() };
            Assert.That(Routing(titlePattern: @"\bjunior\b").Decide(book, null, author, null, null).Shelf,
                Is.SameAs(kids ? _kids : _english));
        }

        [Test]
        public void persisted_invalid_regex_is_ignored()
        {
            var decision = Routing(titlePattern: "[").Decide(new Book { LanguageCode = "en" }, null, new Author(), null, null);
            Assert.That(decision.Shelf, Is.SameAs(_english));
        }

        [Test]
        public void existing_audiobook_on_a_listed_root_wins()
        {
            var files = new[]
            {
                new BookFile { MediaType = "ebook", Path = Path.Combine(_english.Path, "Book.epub") },
                new BookFile { Path = Path.Combine(_english.Path + " Holding", "Book.mp3") },
                new BookFile { Path = Path.Combine(_germanKids.Path, "Book.mp3") }
            };
            var decision = Routing().Decide(new Book { LanguageCode = "en" }, null, new Author(), null, files);
            Assert.That((decision.Shelf, decision.Source, decision.Language, decision.Audience),
                Is.EqualTo((_germanKids, "existing-file", "de", "kids")));
        }

        [TestCase(false, "no shelf root for en/adult")]
        [TestCase(true, "ambiguous shelf roots")]
        public void requires_one_root_in_the_class(bool duplicate, string reason)
        {
            var roots = duplicate ? new[] { _english, new RootFolder { Id = 9, Path = "Other" } } : new[] { _german };
            var decision = Routing(roots).Decide(new Book { LanguageCode = "en" }, null, new Author(), null, null);
            Assert.That(decision.Shelf, Is.Null);
            Assert.That(decision.UndecidedReason, Is.EqualTo(reason));
        }

        [TestCase(AudiobookShelfRoutingMode.Off)]
        [TestCase(AudiobookShelfRoutingMode.LogOnly)]
        [TestCase(AudiobookShelfRoutingMode.Enforce)]
        public void grab_suffix_has_space_free_tokens_and_a_final_quoted_shelf(AudiobookShelfRoutingMode mode)
        {
            var roots = Mock.Of<IRootFolderService>(x => x.All() == new List<RootFolder> { _english, _german });
            var tags = Mock.Of<ITagRepository>(x => x.All() == new List<Tag> { new() { Id = 2, Label = "de" } });
            var config = Mock.Of<IConfigService>(x => x.AudiobookShelfRoutingMode == mode &&
                x.AudiobookShelfGermanTag == "de" && x.AudiobookShelfRootFolderIds == "2");
            var remote = new RemoteBook
            {
                Author = new Author { Id = 17 },
                Books = new() { new Book { Id = 43, Title = "Starfall" } },
                Release = new ReleaseInfo { Title = "Starfall German", DownloadProtocol = DownloadProtocol.Soulseek, Indexer = "Audio Find" }
            };
            var decision = new AudiobookShelfRouter(config, roots, tags, LogManager.GetCurrentClassLogger()).GetRouting()?.DecideGrab(remote);
            if (mode == AudiobookShelfRoutingMode.Off)
            {
                Assert.That(decision, Is.Null);
                Mock.Get(roots).Verify(x => x.All(), Times.Never);
                return;
            }

            var shelf = " shelf=" + System.Text.Json.JsonSerializer.Serialize(_german.Path);
            Assert.That(decision.GrabSuffix(remote), Is.EqualTo(" lang=de audience=adult src=release author=17 book=43" + shelf));
            Assert.That(decision.GrabSuffix(remote, includeRelease: true),
                Is.EqualTo(" lang=de audience=adult src=release protocol=soulseek indexer=Audio%20Find author=17 book=43" + shelf));
        }

        [Test]
        public void grab_suffix_lists_every_book_id_for_an_undecided_bundle()
        {
            var remote = new RemoteBook
            {
                Author = new Author { Id = 17 },
                Books = new() { new Book { Id = 43 }, new Book { Id = 89 } },
                Release = new ReleaseInfo()
            };

            Assert.That(Routing().DecideGrab(remote).GrabSuffix(remote),
                Is.EqualTo(" lang=? audience=adult src=unknown author=17 book=43,89 shelf=\"undecided:multiple%20books\""));
        }

        private AudiobookShelfRouting Routing(RootFolder[] roots = null, string titlePattern = null) =>
            new(roots ?? new[] { _english, _german, _kids, _germanKids }, 2, 3, AudiobookShelfRouting.DefaultKidsGenrePattern, titlePattern);
    }
}
