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
            var decision = Routing().Decide(book, null, new Author { AudiobookRootFolderPath = _english.Path }, null, null);
            Assert.That((decision.Language, decision.Audience, decision.Source), Is.EqualTo((expected, "adult", "wanted-version")));
            Assert.That(decision.UndecidedReason, Is.EqualTo(expected == "?" ? "language" : null));
        }

        [Test]
        public void explicit_release_language_conflicting_with_the_matched_edition_holds()
        {
            var book = new Book { Title = "Cloud Orchard", LanguageCode = "en" };
            var author = new Author { AudiobookRootFolderPath = _english.Path };
            var files = new List<BookFile> { new() { Path = Path.Combine(_english.Path, "Example.m4b"), MediaType = "audiobook" } };

            var decision = Routing().Decide(book, new Edition { Language = "eng" }, author, new[] { "deu" }, files);

            Assert.That(decision.Shelf, Is.Null);
            Assert.That(decision.UndecidedReason, Is.EqualTo("language conflict"));
        }

        [Test]
        public void file_tags_on_a_later_part_conflict_with_the_matched_edition()
        {
            var book = new Book { Title = "Cloud Orchard", LanguageCode = "en" };
            var author = new Author { AudiobookRootFolderPath = _english.Path };
            var files = new[]
            {
                new LocalBook { Path = "Part 1.m4b" },
                new LocalBook { Path = "Part 2.m4b", RawTags = new RawFileTags { AllTags = new() { ["TLAN"] = new() { "deu" } } } }
            };

            var languages = AudiobookShelfLanguage.ForImport(files, book, author);
            var decision = Routing().Decide(book, new Edition { Language = "en" }, author, languages, null);

            Assert.That(decision.Shelf, Is.Null);
            Assert.That(decision.UndecidedReason, Is.EqualTo("language conflict"));
        }

        [TestCase("eng", "deu", "de", "?", "language conflict")]
        [TestCase("deu", "deu", "en", "de", "release")]
        [TestCase(null, "deu", "eng", "de", "release")]
        [TestCase(null, null, "eng", "en", "metadata")]
        [TestCase(null, null, null, "?", "unknown")]
        public void ordinary_row_checks_release_before_edition_and_metadata(string edition, string release, string metadata, string language, string source)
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
            var author = new Author { AudiobookRootFolderPath = _english.Path, Tags = tagged ? new() { 3 } : new() };
            Assert.That(Routing(titlePattern: @"\bjunior\b").Decide(book, null, author, null, null).Shelf,
                Is.SameAs(kids ? _kids : _english));
        }

        [TestCase(false)]
        [TestCase(true)]
        public void a_genreless_book_requires_an_author_shelf_or_other_audience_evidence(bool knownAuthorShelf)
        {
            var book = new Book { Title = "Cloud Orchard", LanguageCode = "en" };
            var author = new Author { AudiobookRootFolderPath = knownAuthorShelf ? _english.Path : null };

            var decision = Routing().Decide(book, null, author, null, null);

            Assert.That(decision.Shelf, Is.EqualTo(knownAuthorShelf ? _english : null));
            Assert.That(decision.Audience, Is.EqualTo(knownAuthorShelf ? "adult" : "?"));
        }

        [Test]
        public void regex_timeout_holds_even_with_an_adult_author_shelf()
        {
            var book = new Book { Title = new string('a', 50000) + "!", LanguageCode = "en" };
            var author = new Author { AudiobookRootFolderPath = _english.Path };
            var decision = Routing(titlePattern: @"\A(?=(a+)+$)").Decide(book, null, author, null, null);

            Assert.That(decision.UndecidedReason, Is.EqualTo("audience"));
        }

        [TestCase(false)]
        [TestCase(true)]
        public void tracked_author_files_supply_audience_only_when_they_agree(bool mixed)
        {
            var author = new Author { Id = 41, AudiobookRootFolderPath = _english.Path };
            var files = new List<BookFile>
            {
                new() { Path = Path.Combine(_german.Path, "Example 1.m4b") },
                new() { Path = Path.Combine(mixed ? _kids.Path : _english.Path, "Example 2.m4b") }
            };
            var media = Mock.Of<IMediaFileService>(x => x.GetMappedFilePathEvidenceByAuthor(author.Id, "audiobook") == files);
            var routing = new AudiobookShelfRouting(new[] { _english, _german, _kids }, 2, 3, null, null, media);

            Assert.That(routing.Decide(new Book { LanguageCode = "en" }, null, author, null, null).Shelf,
                Is.EqualTo(mixed ? null : _english));
        }

        [Test]
        public void unresolved_tag_is_reported_once_and_leaves_the_shelf_undecided()
        {
            using var logs = new LogFactory();
            var memory = new NLog.Targets.MemoryTarget { Layout = "${message}" };
            var logging = new NLog.Config.LoggingConfiguration();
            logging.AddRuleForAllLevels(memory);
            logs.Configuration = logging;
            var roots = Mock.Of<IRootFolderService>(x => x.All() == new List<RootFolder> { _english });
            var tags = Mock.Of<ITagRepository>(x => x.All() == new List<Tag>());
            var config = Mock.Of<IConfigService>(x => x.AudiobookShelfRoutingMode == AudiobookShelfRoutingMode.Enforce &&
                x.AudiobookShelfKidsTag == "example-kids" && x.AudiobookShelfRootFolderIds == "1");
            var router = new AudiobookShelfRouter(config, roots, tags, logs.GetCurrentClassLogger());
            var author = new Author { AudiobookRootFolderPath = _english.Path };

            Assert.That(router.GetRouting().Decide(new Book { LanguageCode = "en" }, null, author, null, null).Shelf, Is.Null);
            router.GetRouting();

            Assert.That(memory.Logs, Is.EqualTo(new[] { "[shelf-routing] Configured shelf tag 'example-kids' does not exist." }));
        }

        [Test]
        public void persisted_invalid_regex_is_ignored()
        {
            var decision = Routing(titlePattern: "[").Decide(new Book { LanguageCode = "en" }, null, new Author { AudiobookRootFolderPath = _english.Path }, null, null);
            Assert.That(decision.Shelf, Is.SameAs(_english));
        }

        [Test]
        public void existing_audiobook_on_a_listed_root_wins()
        {
            var files = new[]
            {
                null,
                new BookFile { Path = "invalid\0file.mp3" },
                new BookFile { Path = " " },
                new BookFile { MediaType = "ebook", Path = Path.Combine(_english.Path, "Book.epub") },
                new BookFile { Path = Path.Combine(_english.Path + " Holding", "Book.mp3") },
                new BookFile { MediaType = "AudioBook", Path = Path.Combine(_germanKids.Path, "Book.mp3") }
            };
            var decision = Routing().Decide(new Book { LanguageCode = "en" }, null, new Author(), null, files);
            Assert.That((decision.Shelf, decision.Source, decision.Language, decision.Audience),
                Is.EqualTo((_germanKids, "existing-file", "de", "kids")));
        }

        [TestCase(false, "no shelf root for en/adult")]
        [TestCase(true, "ambiguous shelf roots")]
        public void requires_one_root_in_the_class(bool duplicate, string reason)
        {
            var roots = duplicate ? new[] { _english, new RootFolder { Id = 9, Path = Path.GetFullPath("Other") } } : new[] { _german };
            var decision = Routing(roots).Decide(new Book { LanguageCode = "en", Genres = new() { "Adult Fiction" } }, null, new Author(), null, null);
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
                Author = new Author { Id = 17, AudiobookRootFolderPath = _german.Path },
                Books = new() { new Book { Id = 43, Title = "Starfall" } },
                Release = new ReleaseInfo { Title = "Starfall German", DownloadProtocol = DownloadProtocol.Soulseek, Indexer = "Audio Find" }
            };
            var decision = new AudiobookShelfRouter(config, roots, tags, LogManager.GetCurrentClassLogger()).GetRouting()?.DecideGrab(remote);
            if (mode == AudiobookShelfRoutingMode.Off)
            {
                Assert.That(decision, Is.Null);
                Mock.Get(roots).Verify(x => x.All(), Times.Never);
                Mock.Get(tags).Verify(x => x.All(), Times.Never);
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
                Is.EqualTo(" lang=? audience=? src=unknown author=17 book=43,89 shelf=\"undecided:multiple%20books\""));
        }

        [Test]
        public void title_pattern_does_not_span_title_and_series()
        {
            var book = new Book { LanguageCode = "en", Title = "Junior", SeriesName = "Patrol" };
            Assert.That(Routing(titlePattern: "Junior Patrol").Decide(book, null, new Author { AudiobookRootFolderPath = _english.Path }, null, null).Shelf, Is.SameAs(_english));
        }

        [Test]
        public void ignores_invalid_roots_and_empty_tag_labels()
        {
            var english = new RootFolder { Id = _english.Id, Path = _english.Path, DefaultTags = new() { 8 } };
            var roots = Mock.Of<IRootFolderService>(x => x.All() == new List<RootFolder>
            {
                null, english, new() { Id = 5 }, new() { Id = 6, Path = " " }, new() { Id = 7, Path = "invalid\0root" }
            });
            var tags = Mock.Of<ITagRepository>(x => x.All() == new List<Tag> { null, new() { Id = 8, Label = "" } });
            var config = Mock.Of<IConfigService>(x => x.AudiobookShelfRoutingMode == AudiobookShelfRoutingMode.LogOnly &&
                x.AudiobookShelfRootFolderIds == "1,5,6,7" && x.AudiobookShelfGermanTag == "" && x.AudiobookShelfKidsTag == " ");
            var routing = new AudiobookShelfRouter(config, roots, tags, LogManager.GetCurrentClassLogger()).GetRouting();
            Assert.That(routing.Decide(new Book { LanguageCode = "en", Genres = new() { "Adult Fiction" } }, null, null, null, null).Shelf, Is.SameAs(english));
        }

        [Test]
        public void missing_book_and_edition_entries_are_safe()
        {
            var routing = Routing();
            Assert.That(routing.Decide(null, null, null, null, null), Is.Null);
            Assert.That(routing.DecideGrab(null), Is.Null);
            Assert.That(routing.DecideGrab(new RemoteBook { Books = null }), Is.Null);
            var remote = new RemoteBook
            {
                Author = new Author { AudiobookRootFolderPath = _german.Path },
                Books = new() { null, new Book { LanguageCode = "en", Editions = new() { null, new Edition { Monitored = true, Language = "de" } } } }
            };
            Assert.That(routing.DecideGrab(remote).Shelf, Is.SameAs(_german));
        }

        [TestCase(null, "unknown")]
        [TestCase("", "unknown")]
        [TestCase(" ", "unknown")]
        [TestCase("A=\"%", "A%3D%22%25")]
        public void suffix_escapes_indexer_and_shelf_and_allows_missing_reason(string indexer, string escaped)
        {
            var remote = new RemoteBook { Release = new ReleaseInfo { Indexer = indexer, DownloadProtocol = DownloadProtocol.Torrent } };
            var shelf = new RootFolder { Path = "Bücher + \"audio\" \\ &" };
            var decision = new AudiobookShelfDecision(shelf, "en", "adult", "edition");
            Assert.That(decision.GrabSuffix(remote, true),
                Is.EqualTo($""" lang=en audience=adult src=edition protocol=torrent indexer={escaped} author=0 book= shelf="B\u00FCcher \u002B \u0022audio\u0022 \\ \u0026" """.TrimEnd()));
            Assert.That((decision with { Shelf = null }).GrabSuffix(remote), Does.EndWith("shelf=\"undecided:\""));
        }

        private AudiobookShelfRouting Routing(RootFolder[] roots = null, string titlePattern = null) =>
            new(roots ?? new[] { _english, _german, _kids, _germanKids }, 2, 3, AudiobookShelfRouting.DefaultKidsGenrePattern, titlePattern);

        [TestCase("und")]
        [TestCase("unknown")]
        [TestCase("mul")]
        [TestCase("zxx")]
        [TestCase("")]
        public void placeholder_languages_do_not_conflict_with_a_known_language(string placeholder)
        {
            var result = AudiobookShelfLanguage.Decide(new Book(), new Edition { Language = placeholder },
                new[] { placeholder, "English" });
            Assert.That(result.Language, Is.EqualTo("en"));
        }

        [TestCase("English (US)", "en")]
        [TestCase("English / US", "en")]
        [TestCase("de-DE", "de")]
        public void embedded_language_qualifiers_do_not_add_a_language(string tag, string expected)
        {
            var file = new LocalBook { Path = "Incoming [French].mp3",
                RawTags = new RawFileTags { AllTags = new() { ["LANGUAGE"] = new() { tag } } } };
            var book = new Book();
            var detected = AudiobookShelfLanguage.ForImport(new[] { file }, book, new Author());
            Assert.That(AudiobookShelfLanguage.Decide(book, null, detected).Language, Is.EqualTo(expected));
        }

        [TestCase("07 - Let It Go.mp3")]
        [TestCase("12 - Wie es war.mp3")]
        [TestCase("Example - Narrated by Dan.mp3")]
        [TestCase("French Quarter.mp3")]
        public void chapter_series_and_narrator_names_do_not_supply_language(string path)
        {
            var files = new[] { new LocalBook { Path = path, Narrator = "Dan" } };
            var languages = AudiobookShelfLanguage.ForImport(files, new Book { SeriesName = "French Quarter" }, new Author());
            Assert.That(languages, Is.Empty);
        }

        [TestCase(false)]
        [TestCase(true)]
        public void filenames_are_a_fallback_for_explicit_release_language(bool explicitRelease)
        {
            var files = new[]
            {
                new LocalBook { Path = "Cloud Orchard [German].m4b",
                    FolderTrackInfo = new ParsedBookInfo { ReleaseTitle = "Cloud Orchard [German]" },
                    DetectedReleaseLanguages = explicitRelease ? new[] { "English" } : null }
            };
            var book = new Book { Title = "Cloud Orchard" };
            var languages = AudiobookShelfLanguage.ForImport(files, book, new Author());
            Assert.That(AudiobookShelfLanguage.Decide(book, null, languages).Language, Is.EqualTo(explicitRelease ? "en" : "de"));
        }
    }
}
