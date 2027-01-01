using System.Collections.Generic;
using System.Linq;
using NLog;
using NLog.Config;
using NLog.Targets;
using NUnit.Framework;
using NzbDrone.Core.Books;
using NzbDrone.Core.Indexers;
using NzbDrone.Core.Indexers.Newznab;
using NzbDrone.Core.IndexerSearch.Definitions;

namespace Chaptarr.Core.Test.Indexers
{
    [TestFixture]
    public class NewznabRequestGeneratorFixture
    {
        private const string AudibleStyleTitle = "Harry Potter and the Goblet of Fire, Book 4";
        private const string TitleInUrl = "Harry%20Potter%20and%20the%20Goblet%20of%20Fire";
        private const string BookNumberInUrl = "Book%204";

        private sealed class StubCapabilitiesProvider : INewznabCapabilitiesProvider
        {
            private readonly NewznabCapabilities _capabilities;

            public StubCapabilitiesProvider(NewznabCapabilities capabilities)
            {
                _capabilities = capabilities;
            }

            public NewznabCapabilities GetCapabilities(NewznabSettings settings, int? proxyId) => _capabilities;
        }

        private static NewznabRequestGenerator CreateGenerator(bool supportsBookSearch = true, Logger logger = null, string indexerName = "Fixture Newznab")
        {
            var capabilities = new NewznabCapabilities
            {
                SupportedSearchParameters = new[] { "q" },
                SupportedBookSearchParameters = supportsBookSearch ? new[] { "q", "author", "title" } : new[] { "q" }
            };

            return new NewznabRequestGenerator(new StubCapabilitiesProvider(capabilities), logger ?? LogManager.GetCurrentClassLogger(), indexerName)
            {
                MaxPages = 1,
                Settings = new NewznabSettings
                {
                    BaseUrl = "http://indexer.test",
                    ApiPath = "/api",
                    ApiKey = "key",
                    Categories = new[] { 3030, 7020 }
                }
            };
        }

        private static BookSearchCriteria Criteria(string title, bool interactive, string author = "J.K. Rowling")
        {
            return new BookSearchCriteria
            {
                Author = new Author { Name = author },
                BookTitle = title,
                InteractiveSearch = interactive
            };
        }

        private static List<string> UrlsInTier(IndexerPageableRequestChain chain, int tier)
        {
            return chain.GetTier(tier).SelectMany(requests => requests).Select(request => request.Url.FullUri).ToList();
        }

        [Test]
        public void should_route_imported_retired_endpoint_without_changing_saved_settings()
        {
            var generator = CreateGenerator();
            generator.Settings.BaseUrl = "http://api.nzb.su";
            var urls = UrlsInTier(generator.GetRecentRequests(), 0);
            Assert.That(urls, Is.Not.Empty);
            Assert.That(urls, Has.All.StartsWith("https://api.nzb.life/api?"));
            Assert.That(urls, Has.All.Contains("apikey=key"));
            Assert.That(generator.Settings.BaseUrl, Is.EqualTo("http://api.nzb.su"));
        }

        [Test]
        [TestCase(true)]
        [TestCase(false)]
        public void should_add_a_book_number_fallback_as_the_last_tier(bool interactive)
        {
            var generator = CreateGenerator();
            var plain = generator.GetSearchRequests(Criteria("Harry Potter and the Goblet of Fire", interactive));
            var chain = generator.GetSearchRequests(Criteria(AudibleStyleTitle, interactive));

            Assert.That(chain.Tiers, Is.EqualTo(plain.Tiers + 1));

            var fallback = UrlsInTier(chain, chain.Tiers - 1);
            Assert.That(fallback, Is.Not.Empty);
            Assert.That(fallback, Has.All.Contains(TitleInUrl));
            Assert.That(fallback, Has.None.Contains(BookNumberInUrl));
        }

        [Test]
        public void should_keep_the_book_number_in_every_tier_before_the_fallback()
        {
            var generator = CreateGenerator();
            var interactive = generator.GetSearchRequests(Criteria(AudibleStyleTitle, interactive: true));

            for (var tier = 0; tier < interactive.Tiers - 1; tier++)
            {
                Assert.That(UrlsInTier(interactive, tier), Is.Not.Empty.And.All.Contains(BookNumberInUrl), $"tier {tier}");
            }
        }

        [Test]
        public void should_search_the_fallback_by_title_and_by_query_when_the_indexer_supports_book_search()
        {
            var interactive = CreateGenerator(supportsBookSearch: true).GetSearchRequests(Criteria(AudibleStyleTitle, interactive: true));

            var fallback = UrlsInTier(interactive, interactive.Tiers - 1);

            Assert.That(fallback, Has.Some.Contains("t=book").And.Some.Contains("&title=" + TitleInUrl));
            Assert.That(fallback, Has.Some.Contains("t=search").And.Some.Contains("&q=" + TitleInUrl));
        }

        [Test]
        public void should_search_the_fallback_by_query_only_when_the_indexer_has_no_book_search()
        {
            var interactive = CreateGenerator(supportsBookSearch: false).GetSearchRequests(Criteria(AudibleStyleTitle, interactive: true));

            var fallback = UrlsInTier(interactive, interactive.Tiers - 1);

            Assert.That(fallback, Is.Not.Empty.And.All.Contains("t=search"));
            Assert.That(fallback, Has.All.Contains("&q=" + TitleInUrl));
            Assert.That(fallback, Has.None.Contains(BookNumberInUrl));
        }

        [TestCase(true)]
        [TestCase(false)]
        public void should_ask_for_both_german_spellings_within_each_tier(bool supportsBookSearch)
        {
            var generator = CreateGenerator(supportsBookSearch);
            var plain = generator.GetSearchRequests(Criteria("Kitchen Traders", interactive: false));
            var chain = generator.GetSearchRequests(Criteria("Küchenhändler", interactive: false, author: "Jörg Müller"));

            Assert.That(chain.Tiers, Is.EqualTo(plain.Tiers));

            for (var tier = 0; tier < chain.Tiers; tier++)
            {
                var urls = UrlsInTier(chain, tier);

                Assert.That(UrlsInTier(plain, tier), Has.Count.EqualTo(1), $"tier {tier}");
                Assert.That(urls, Has.Count.EqualTo(2), $"tier {tier}");
                Assert.That(urls[0], Does.Contain("Kuchenhandler").And.Not.Contain("Kuechenhaendler"), $"tier {tier}");
                Assert.That(urls[1], Does.Contain("Kuechenhaendler").And.Not.Contain("Kuchenhandler"), $"tier {tier}");
                Assert.That(urls[1], Does.Not.Contain("Jorg"), $"tier {tier}");
            }
        }

        [Test]
        public void should_not_repeat_title_only_queries_when_only_the_author_has_german_letters()
        {
            var chain = CreateGenerator().GetSearchRequests(Criteria("Dune", interactive: false, author: "Jörg Müller"));
            var counts = Enumerable.Range(0, chain.Tiers).Select(tier => UrlsInTier(chain, tier).Count);

            // author + title, title, title + author, author + title (reversed), title
            Assert.That(counts, Is.EqualTo(new[] { 2, 1, 2, 2, 1 }));
        }

        [Test]
        public void should_ask_for_both_german_spellings_in_author_searches()
        {
            var generator = CreateGenerator();
            var german = generator.GetSearchRequests(new AuthorSearchCriteria { Author = new Author { Name = "Jörg Müller" } });
            var plain = generator.GetSearchRequests(new AuthorSearchCriteria { Author = new Author { Name = "Frank Herbert" } });

            Assert.Multiple(() =>
            {
                Assert.That(UrlsInTier(german, 0), Has.Some.Contains("&author=Jorg%20Muller").And.Some.Contains("&author=Joerg%20Mueller"));
                Assert.That(UrlsInTier(german, 1), Has.Some.Contains("&q=Jorg%20Muller").And.Some.Contains("&q=Joerg%20Mueller"));
                Assert.That(UrlsInTier(plain, 0), Has.Count.EqualTo(1));
                Assert.That(UrlsInTier(plain, 1), Has.Count.EqualTo(1));
            });
        }

        [Test]
        public void should_place_reversed_author_title_query_in_a_fallback_tier()
        {
            var generator = CreateGenerator(supportsBookSearch: false);
            var chain = generator.GetSearchRequests(Criteria("Goroth", interactive: true, author: "Neven Iliev"));

            var primary = UrlsInTier(chain, 0);
            var reversed = UrlsInTier(chain, 1);

            Assert.Multiple(() =>
            {
                Assert.That(primary, Has.Count.EqualTo(1));
                Assert.That(primary.Single(), Does.Contain("&q=Goroth+Neven%20Iliev"));
                Assert.That(reversed, Has.Count.EqualTo(1));
                Assert.That(reversed.Single(), Does.Contain("&q=Neven%20Iliev+Goroth"));
            });
        }

        [Test]
        public void should_drop_a_fractional_book_number_in_the_fallback()
        {
            var interactive = CreateGenerator().GetSearchRequests(Criteria("The Hedge Knight, Book 0.5", interactive: true, author: "George R.R. Martin"));

            var fallback = UrlsInTier(interactive, interactive.Tiers - 1);

            Assert.That(fallback, Is.Not.Empty.And.All.Contains("Hedge%20Knight"));
            Assert.That(fallback, Has.None.Contains("Book"));
        }

        [Test]
        public void should_give_automatic_search_the_same_fallback_as_interactive_search()
        {
            // SeerrNG requests and missing-book searches are automatic; without this tier they never
            // find uploads named without the Audible ", Book N" suffix.
            var generator = CreateGenerator();
            var automatic = generator.GetSearchRequests(Criteria(AudibleStyleTitle, interactive: false));
            var interactive = generator.GetSearchRequests(Criteria(AudibleStyleTitle, interactive: true));

            Assert.That(automatic.Tiers, Is.EqualTo(interactive.Tiers));
            Assert.That(UrlsInTier(automatic, automatic.Tiers - 1), Is.EquivalentTo(UrlsInTier(interactive, interactive.Tiers - 1)));
        }

        [Test]
        public void should_not_add_a_fallback_when_the_title_has_no_book_number()
        {
            var generator = CreateGenerator();
            var automatic = generator.GetSearchRequests(Criteria("The Book of Lost Things", interactive: false, author: "John Connolly"));
            var interactive = generator.GetSearchRequests(Criteria("The Book of Lost Things", interactive: true, author: "John Connolly"));

            Assert.That(interactive.Tiers, Is.EqualTo(automatic.Tiers));
        }

        [Test]
        public void should_not_add_a_fallback_when_the_title_is_only_a_book_number()
        {
            var generator = CreateGenerator();
            var automatic = generator.GetSearchRequests(Criteria("Book 4", interactive: false));
            var interactive = generator.GetSearchRequests(Criteria("Book 4", interactive: true));

            Assert.That(interactive.Tiers, Is.EqualTo(automatic.Tiers));
        }

        [Test]
        public void should_warn_when_no_categories_are_selected_for_the_searched_media_type()
        {
            var memory = new MemoryTarget("newznab-category-warning")
            {
                Layout = "${level}|${message}"
            };
            var configuration = new LoggingConfiguration();
            configuration.AddRule(LogLevel.Warn, LogLevel.Fatal, memory);
            using var logFactory = new LogFactory { Configuration = configuration };

            var generator = CreateGenerator(logger: logFactory.GetLogger("NewznabRequestGeneratorFixture"), indexerName: "Ebook Only Indexer");
            generator.Settings.Categories = new[] { 7000, 7020 };
            var criteria = Criteria("The Book of Lost Things", interactive: true);
            criteria.Books = new List<Book> { new Book { MediaType = BookMediaType.Audiobook } };

            var requests = generator.GetSearchRequests(criteria);
            var generatedRequests = requests.GetTier(0).SelectMany(tier => tier).ToList();

            Assert.That(generatedRequests, Is.Empty);
            Assert.That(memory.Logs, Has.Count.EqualTo(1));
            Assert.That(memory.Logs.Single(), Does.StartWith("Warn|").And.Contain("Ebook Only Indexer").And.Contain("audiobook"));
        }
    }
}
