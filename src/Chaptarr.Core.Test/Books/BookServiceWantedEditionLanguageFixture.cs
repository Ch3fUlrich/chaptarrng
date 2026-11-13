using System;
using System.Collections.Generic;
using System.Data;
using System.IO.Abstractions;
using System.Linq;
using NLog;
using NUnit.Framework;
using NzbDrone.Common.Messaging;
using NzbDrone.Core.Books;
using NzbDrone.Core.Datastore;
using NzbDrone.Core.MediaFiles;
using NzbDrone.Core.Messaging.Events;
using NzbDrone.Core.RootFolders;
using NzbDrone.Core.Qualities;
using NzbDrone.Core.Profiles.Qualities;

namespace Chaptarr.Core.Test.Books
{
    [TestFixture]
    public class BookServiceWantedEditionLanguageFixture
    {
        private sealed class StubEventAggregator : IEventAggregator
        {
            public void PublishEvent<TEvent>(TEvent @event) where TEvent : class, IEvent
            {
            }
        }

        private sealed class StubAuthorService : IAuthorService
        {
            private readonly Dictionary<int, Author> _authorsById;

            public StubAuthorService(params Author[] authors)
            {
                _authorsById = (authors ?? Array.Empty<Author>()).Where(a => a != null).ToDictionary(a => a.Id);
            }

            public Author GetAuthor(int authorId) => _authorsById.TryGetValue(authorId, out var a) ? a : null;

            public List<Author> GetAuthors(IEnumerable<int> authorIds) => throw new NotImplementedException();
            public Author AddAuthor(Author newAuthor, bool doRefresh) => throw new NotImplementedException();
            public List<Author> AddAuthors(List<Author> newAuthors, bool doRefresh) => throw new NotImplementedException();
            public Author FindByProviderId(string provider, string providerId) => throw new NotImplementedException();
            public Author FindByName(string title) => throw new NotImplementedException();
            public Author FindByNameInexact(string title) => throw new NotImplementedException();
            public List<Author> GetCandidates(string title) => throw new NotImplementedException();
            public List<Author> GetReportCandidates(string reportTitle) => throw new NotImplementedException();
            public void DeleteAuthor(int authorId, bool deleteFiles, bool addImportListExclusion = false) => throw new NotImplementedException();
            public List<Author> GetAllAuthors(bool bypassCache = false) => throw new NotImplementedException();
            public Dictionary<int, List<int>> GetAllAuthorTags() => throw new NotImplementedException();
            public List<Author> AllForTag(int tagId) => throw new NotImplementedException();
            public Author UpdateAuthor(Author author) => throw new NotImplementedException();
            public Author UpdateAuthorProgressiveSettings(Author author, int? audiobookQualityProfileId, int? audiobookMetadataProfileId, int? audiobookMonitorExisting, bool? audiobookMonitorFuture, int? ebookQualityProfileId, int? ebookMetadataProfileId, int? ebookMonitorExisting, bool? ebookMonitorFuture, string rootFolderPath) => throw new NotImplementedException();
            public List<Author> UpdateAuthors(List<Author> authors, bool useExistingRelativeFolder) => throw new NotImplementedException();
            public Dictionary<int, string> AllAuthorPaths() => throw new NotImplementedException();
            public bool AuthorPathExists(string folder) => throw new NotImplementedException();
            public void RemoveAddOptions(Author author) => throw new NotImplementedException();
            public void SetMediaTypeMonitoring(int authorId, string mediaType, bool monitored) => throw new NotImplementedException();
            public long GetAuthorSizeForMediaType(int authorId, string mediaType) => throw new NotImplementedException();
            public void UpdateLastSelectedMediaType(int authorId, string mediaType) => throw new NotImplementedException();
            public List<Book> GetAuthorBooksFromCache(int authorId) => throw new NotImplementedException();
            public List<int> GetAuthorIdsByMetadataProfileId(int metadataProfileId) => throw new NotImplementedException();
            public void ClearAuthorCache() => throw new NotImplementedException();
        }

        private sealed class StubMediaFileService : IMediaFileService
        {
            public List<BookFile> GetFilesByBooksForDisplay(List<int> bookIds) => GetFilesByBooks(bookIds);
            public Dictionary<int, List<BookFile>> FilesByBookId { get; } = new Dictionary<int, List<BookFile>>();

            public List<BookFile> GetFilesByEdition(int editionId) => new List<BookFile>();

            public BookFile Add(BookFile bookFile) => throw new NotImplementedException();
            public void AddMany(List<BookFile> bookFiles) => throw new NotImplementedException();
            public void Update(BookFile bookFile) => throw new NotImplementedException();
            public void Update(List<BookFile> bookFiles) => throw new NotImplementedException();
            public void Delete(BookFile bookFile, DeleteMediaFileReason reason) => throw new NotImplementedException();
            public void DeleteMany(List<BookFile> bookFiles, DeleteMediaFileReason reason) => throw new NotImplementedException();
            public List<IFileInfo> FilterUnchangedFiles(List<IFileInfo> files, FilterFilesType filter) => files;
            public List<BookFile> GetFilesByAuthor(int authorId) => throw new NotImplementedException();
            public List<BookFile> GetFilesByBook(int bookId) => FilesByBookId.TryGetValue(bookId, out var files) ? files : new List<BookFile>();
            public List<BookFile> GetFilesByBooks(List<int> bookIds) => bookIds.SelectMany(id => FilesByBookId.TryGetValue(id, out var files) ? files : new List<BookFile>()).ToList();
            public List<BookFile> GetUnmappedFiles() => throw new NotImplementedException();
            public BookFile Get(int id) => throw new NotImplementedException();
            public List<BookFile> Get(IEnumerable<int> ids) => throw new NotImplementedException();
            public List<BookFile> GetFilesWithBasePath(string path) => throw new NotImplementedException();
            public List<BookFile> GetFilesWithBasePath(string path, string mediaType) => throw new NotImplementedException();
            public List<BookFile> GetFileWithPath(List<string> path) => throw new NotImplementedException();
            public BookFile GetFileWithPath(string path) => throw new NotImplementedException();
            public void UpdateMediaInfo(List<BookFile> bookFiles) => throw new NotImplementedException();
            public List<BookFile> GetFilesByAuthorAndMediaType(int authorId, string mediaType) => throw new NotImplementedException();
        }

        private sealed class InMemoryEditionService : IEditionService
        {
            public List<Edition> GetMonitoredEditionsForBookList(BookMediaType? mediaType) => throw new NotImplementedException();
            private readonly Dictionary<int, List<Edition>> _editionsByBookId = new Dictionary<int, List<Edition>>();
            private int _nextId = 1000;

            public void Seed(int bookId, params Edition[] editions)
            {
                _editionsByBookId[bookId] = editions?.Where(e => e != null).ToList() ?? new List<Edition>();
            }

            public List<Edition> GetEditionsByBook(int bookId)
            {
                return _editionsByBookId.TryGetValue(bookId, out var editions) ? editions.ToList() : new List<Edition>();
            }

            public List<Edition> GetEditionsByBook(IEnumerable<int> bookIds)
            {
                var result = new List<Edition>();
                foreach (var bookId in bookIds ?? Array.Empty<int>())
                {
                    result.AddRange(GetEditionsByBook(bookId));
                }
                return result;
            }

            public void InsertMany(List<Edition> editions)
            {
                foreach (var edition in editions ?? new List<Edition>())
                {
                    if (edition.Id <= 0)
                    {
                        edition.Id = _nextId++;
                    }

                    if (!_editionsByBookId.TryGetValue(edition.BookId, out var list))
                    {
                        list = new List<Edition>();
                        _editionsByBookId[edition.BookId] = list;
                    }

                    list.Add(edition);
                }
            }

            public List<Edition> SetMonitored(Edition edition, bool isManualSelection = false)
            {
                return new List<Edition>();
            }

            public Edition GetEdition(int id) => _editionsByBookId.Values.SelectMany(e => e).FirstOrDefault(e => e.Id == id);
            public List<Edition> GetEditions(IEnumerable<int> ids) => throw new NotImplementedException();
            public Edition GetEditionByForeignEditionId(string foreignEditionId) => throw new NotImplementedException();
            public Edition GetEditionByHardcoverEditionId(string hardcoverEditionId) => throw new NotImplementedException();
            public Edition GetEditionByGoodreadsEditionId(long goodreadsEditionId) => throw new NotImplementedException();
            public Edition GetEditionByGoogleBooksEditionId(string googleBooksEditionId) => throw new NotImplementedException();
            public Edition GetEditionByOpenLibraryEditionId(string openLibraryEditionId) => throw new NotImplementedException();
            public Edition GetEditionByProviderAndId(string providerPrefix, string providerId) => throw new NotImplementedException();
            public System.Collections.Generic.List<Edition> GetEditionsByProviderAndId(string providerPrefix, string providerId) => new System.Collections.Generic.List<Edition>();
            public List<Edition> GetAllMonitoredEditions() => throw new NotImplementedException();
            public void InsertMany(List<Edition> editions, IDbConnection connection, IDbTransaction transaction) => throw new NotImplementedException();
            public void UpdateMany(List<Edition> editions) => throw new NotImplementedException();
            public void DeleteMany(List<Edition> editions) => throw new NotImplementedException();
            public List<Edition> GetEditionsForRefresh(int bookId) => throw new NotImplementedException();
            public List<Edition> GetEditionsByAuthor(int authorId) => throw new NotImplementedException();
            public Edition FindByTitle(int authorId, string title) => throw new NotImplementedException();
            public Edition FindByTitleInexact(int authorId, string title) => throw new NotImplementedException();
            public List<Edition> GetCandidates(int authorId, string title) => throw new NotImplementedException();
        }

        private sealed class InMemoryBookRepository : IBookRepository
        {
            private readonly Dictionary<int, Book> _booksById = new Dictionary<int, Book>();
            private int _nextId = 1000;

            public InMemoryBookRepository(params Book[] seed)
            {
                foreach (var b in seed ?? Array.Empty<Book>())
                {
                    if (b == null) continue;
                    _booksById[b.Id] = b;
                }
            }

            public Book Get(int id) => _booksById.TryGetValue(id, out var book) ? book : null;

            public IEnumerable<Book> Get(IEnumerable<int> ids)
            {
                return (ids ?? Array.Empty<int>())
                    .Select(Get)
                    .Where(b => b != null)
                    .ToList();
            }

            public Book Upsert(Book model)
            {
                if (model.Id <= 0)
                {
                    model.Id = _nextId++;
                }

                _booksById[model.Id] = model;
                return model;
            }

            public List<Book> GetBooksByAuthorId(int authorId) => _booksById.Values.Where(b => b.AuthorId == authorId).ToList();
            public List<Book> GetBooks(int authorId) => GetBooksByAuthorId(authorId);

            public IEnumerable<Book> FindExisting(IEnumerable<int> ids) => Get(ids);
            public IEnumerable<Book> All() => _booksById.Values.ToList();
            public int Count() => _booksById.Count;
            public Book Find(int id) => Get(id);
            public Book Insert(Book model) => Upsert(model);
            public Book Update(Book model) => Upsert(model);
            public void SetFields(Book model, params System.Linq.Expressions.Expression<Func<Book, object>>[] properties) => throw new NotImplementedException();
            public void Delete(Book model) => throw new NotImplementedException();
            public void Delete(int id) => throw new NotImplementedException();
            public void InsertMany(IList<Book> model) => throw new NotImplementedException();
            public void InsertMany(IList<Book> model, IDbConnection connection, IDbTransaction transaction) => throw new NotImplementedException();
            public void UpdateMany(IList<Book> model) { foreach (var b in model) { Upsert(b); } }
            public void SetFields(IList<Book> models, params System.Linq.Expressions.Expression<Func<Book, object>>[] properties) => throw new NotImplementedException();
            public void DeleteMany(List<Book> model) => throw new NotImplementedException();
            public void DeleteMany(IEnumerable<int> ids) => throw new NotImplementedException();
            public void Purge(bool vacuum = false) => throw new NotImplementedException();
            public bool HasItems() => throw new NotImplementedException();
            public Book Single() => throw new NotImplementedException();
            public Book SingleOrDefault() => throw new NotImplementedException();
            public PagingSpec<Book> GetPaged(PagingSpec<Book> pagingSpec) => throw new NotImplementedException();
            public List<Book> GetLastBooks(IEnumerable<int> authorIds) => throw new NotImplementedException();
            public List<Book> GetNextBooks(IEnumerable<int> authorIds) => throw new NotImplementedException();
            public List<Book> GetBooksForRefresh(int authorId, IEnumerable<string> providerIds) => throw new NotImplementedException();
            public List<Book> GetBooksByFileIds(IEnumerable<int> fileIds) => throw new NotImplementedException();
            public Book FindByTitle(int authorId, string title) => throw new NotImplementedException();
            public Book FindByIsbn(string isbn) => throw new NotImplementedException();
            public Book FindByAsin(string asin) => throw new NotImplementedException();
            public Book FindByProviderIds(string hardcoverBookId = null, string goodreadsBookId = null, string openLibraryWorkId = null) => throw new NotImplementedException();
            public Book FindByProviderIdAndMediaType(string provider, string providerId, BookMediaType mediaType) => throw new NotImplementedException();
            public List<Book> FindAllByProviderIdAndMediaType(string provider, string providerId, BookMediaType mediaType) => throw new NotImplementedException();
            public Book FindBySlug(string titleSlug) => throw new NotImplementedException();
            public PagingSpec<Book> BooksWithoutFiles(PagingSpec<Book> pagingSpec) => throw new NotImplementedException();
            public PagingSpec<Book> BooksWhereCutoffUnmet(PagingSpec<Book> pagingSpec, List<QualitiesBelowCutoff> qualitiesBelowCutoff) => throw new NotImplementedException();
            public List<Book> BooksBetweenDates(DateTime startDate, DateTime endDate, bool includeUnmonitored) => throw new NotImplementedException();
            public List<Book> AuthorBooksBetweenDates(Author author, DateTime startDate, DateTime endDate, bool includeUnmonitored) => throw new NotImplementedException();
            public void SetMonitoredFlat(Book book, bool monitored) => throw new NotImplementedException();
            public void SetMonitored(IEnumerable<int> ids, bool monitored) => throw new NotImplementedException();
            public void SetMonitoredForMediaType(IEnumerable<int> ids, string mediaType, bool monitored) => throw new NotImplementedException();
            public List<Book> GetAuthorBooksWithFiles(Author author) => throw new NotImplementedException();
            public List<Book> GetBooksBySeries(int seriesId) => throw new NotImplementedException();
            public List<Book> GetMonitoredBooksForAuthor(int authorId, string mediaType) => throw new NotImplementedException();
            public void SetMonitoringForAuthorBooks(int authorId, string mediaType, bool monitored) => throw new NotImplementedException();
            public void UpdateMonitoringByAuthorAndMediaType(int authorId, BookMediaType mediaType, bool monitored, IEnumerable<int> exceptBookIds = null) => throw new NotImplementedException();
            public BookBucketResource GetBookBuckets(string sortKey, string sortDirection, bool includeUnmonitored = false, string mediaType = null, bool? downloaded = null) => throw new NotImplementedException();
            public PagedBookResource GetBooksPaged(int offset, int pageSize, string sortKey, string sortDirection, bool includeUnmonitored = false, string mediaType = null, bool? downloaded = null) => throw new NotImplementedException();
        }

        private sealed class StubSeriesBookLinkRepository : ISeriesBookLinkRepository
        {
            public HashSet<int> GetClaimedBookIdsForSeriesIdentity(BookMediaType mediaType, string goodreadsSeriesId, string hardcoverSeriesId, string openLibrarySeriesId) => throw new NotImplementedException();

            public List<SeriesBookLink> BaseLinks { get; set; } = new List<SeriesBookLink>();
            public List<SeriesBookLink> Inserted { get; } = new List<SeriesBookLink>();

            public List<SeriesBookLink> GetLinksByBook(List<int> bookIds)
            {
                var idSet = bookIds?.ToHashSet() ?? new HashSet<int>();
                return BaseLinks.Where(l => idSet.Contains(l.BookId)).ToList();
            }

            public void InsertMany(IList<SeriesBookLink> model)
            {
                Inserted.AddRange(model);
            }

            public HashSet<int> GetClaimedBookIdsForSeriesIdentity(BookMediaType mediaType, string goodreadsSeriesId) => new HashSet<int>();

            public IEnumerable<SeriesBookLink> All() => throw new NotImplementedException();
            public int Count() => throw new NotImplementedException();
            public SeriesBookLink Find(int id) => throw new NotImplementedException();
            public SeriesBookLink Get(int id) => throw new NotImplementedException();
            public IEnumerable<SeriesBookLink> Get(IEnumerable<int> ids) => throw new NotImplementedException();
            public SeriesBookLink Insert(SeriesBookLink model) => throw new NotImplementedException();
            public SeriesBookLink Update(SeriesBookLink model) => throw new NotImplementedException();
            public SeriesBookLink Upsert(SeriesBookLink model) => throw new NotImplementedException();
            public void SetFields(SeriesBookLink model, params System.Linq.Expressions.Expression<Func<SeriesBookLink, object>>[] properties) => throw new NotImplementedException();
            public void Delete(SeriesBookLink model) => throw new NotImplementedException();
            public void Delete(int id) => throw new NotImplementedException();
            public void InsertMany(IList<SeriesBookLink> model, IDbConnection connection, IDbTransaction transaction) => throw new NotImplementedException();
            public void UpdateMany(IList<SeriesBookLink> model) => throw new NotImplementedException();
            public void SetFields(IList<SeriesBookLink> models, params System.Linq.Expressions.Expression<Func<SeriesBookLink, object>>[] properties) => throw new NotImplementedException();
            public void DeleteMany(List<SeriesBookLink> model) => throw new NotImplementedException();
            public void DeleteMany(IEnumerable<int> ids) => throw new NotImplementedException();
            public void Purge(bool vacuum = false) => throw new NotImplementedException();
            public bool HasItems() => throw new NotImplementedException();
            public SeriesBookLink Single() => throw new NotImplementedException();
            public SeriesBookLink SingleOrDefault() => throw new NotImplementedException();
            public PagingSpec<SeriesBookLink> GetPaged(PagingSpec<SeriesBookLink> pagingSpec) => throw new NotImplementedException();
            public List<SeriesBookLink> GetLinksBySeries(int seriesId) => throw new NotImplementedException();
            public List<SeriesBookLink> GetLinksBySeriesAndAuthor(int seriesId, string foreignAuthorId) => throw new NotImplementedException();
        }

        private sealed class StubMultiCopySeriesService : IMultiCopySeriesService
        {
            public Dictionary<string, List<Series>> VariantsByBaseId { get; } = new Dictionary<string, List<Series>>(StringComparer.OrdinalIgnoreCase);

            public List<Series> GetAllVariants(string baseSeriesId, BookMediaType? mediaType = null)
            {
                var variants = VariantsByBaseId.TryGetValue(baseSeriesId, out var list) ? list : new List<Series>();
                return mediaType.HasValue ? variants.Where(s => s.MediaType == mediaType.Value).ToList() : variants;
            }

            public string GenerateSeriesVariantId(string baseSeriesId, string narratorName) => throw new NotImplementedException();
            public Series CreateNarratorVariant(Series baseSeries, string narratorName) => throw new NotImplementedException();
            public Series GetOrCreateNarratorVariant(Series baseSeries, string narratorName) => throw new NotImplementedException();
            public int GetNextVariantNumber(string baseSeriesId, BookMediaType? mediaType = null) => throw new NotImplementedException();
        }

        [TestCase("de")]
        [TestCase("ger")]
        [TestCase("deu")]
        public void AddWantedEdition_Language_RowLanguageMatchesProfileFilter(string requested)
        {
            var author = new Author { Id = 1, Name = "Test Author" };
            var englishEdition = new Edition { Id = 101, BookId = 20, Title = "English", ForeignEditionId = "eng-1", ReadingFormatId = 3, Monitored = true, Language = "eng" };
            var germanEdition = new Edition { Id = 102, BookId = 20, Title = "German", ForeignEditionId = "ger-1", ReadingFormatId = 3, Monitored = false, Language = "deu" };

            var baseBook = new Book
            {
                Id = 20,
                AuthorId = author.Id,
                Title = "Test Book",
                TitleSlug = "test-book",
                MediaType = BookMediaType.Ebook,
                HardcoverBookId = "hc:1",
                BaseBookId = "hc:1",
                Editions = new List<Edition> { englishEdition, germanEdition }
            };

            var editions = new InMemoryEditionService();
            editions.Seed(baseBook.Id, englishEdition, germanEdition);

            var repo = new InMemoryBookRepository(baseBook);
            var mediaFiles = new StubMediaFileService();

            var sut = new BookService(
                repo,
                editions,
                new StubEventAggregator(),
                new StubAuthorService(author),
                mediaFiles,
                rootFolderService: null,
                seriesBookLinkRepository: null,
                multiCopySeriesService: new StubMultiCopySeriesService(),
                logger: LogManager.GetCurrentClassLogger());

            var result = sut.AddWantedEdition(baseBook.Id, new WantedEditionSelection { Language = requested, MediaType = BookMediaType.Ebook });

            NzbDrone.Core.Books.Services.EditionMetadataProfileFilter.ParseAllowedLanguages("deu", out var allowedLanguages, out _, out _, out _);

            Assert.That(result.Book.LanguageCode, Is.EqualTo("deu"));
            Assert.That(allowedLanguages, Does.Contain(result.Book.LanguageCode));
        }

        [Test]
        public void AddWantedEdition_EditionIdWithUnknownFormat_IsAccepted()
        {
            var author = new Author { Id = 1, Name = "Test Author" };
            var englishEdition = new Edition { Id = 101, BookId = 20, Title = "English", ForeignEditionId = "eng-1", ReadingFormatId = 3, Monitored = true, Language = "eng" };
            var germanEdition = new Edition { Id = 102, BookId = 20, Title = "German", ForeignEditionId = "ger-1", ReadingFormatId = null, Monitored = false, Language = "deu" };

            var baseBook = new Book
            {
                Id = 20,
                AuthorId = author.Id,
                Title = "Test Book",
                TitleSlug = "test-book",
                MediaType = BookMediaType.Audiobook,
                HardcoverBookId = "hc:1",
                BaseBookId = "hc:1",
                Editions = new List<Edition> { englishEdition, germanEdition }
            };

            var editions = new InMemoryEditionService();
            editions.Seed(baseBook.Id, englishEdition, germanEdition);

            var repo = new InMemoryBookRepository(baseBook);
            var mediaFiles = new StubMediaFileService();

            var sut = new BookService(
                repo,
                editions,
                new StubEventAggregator(),
                new StubAuthorService(author),
                mediaFiles,
                rootFolderService: null,
                seriesBookLinkRepository: null,
                multiCopySeriesService: new StubMultiCopySeriesService(),
                logger: LogManager.GetCurrentClassLogger());

            var result = sut.AddWantedEdition(baseBook.Id, new WantedEditionSelection { EditionId = germanEdition.Id, AsNewVariant = true });

            Assert.That(result.Created, Is.True);
            Assert.That(result.Book.Id, Is.Not.EqualTo(baseBook.Id));
        }

        [Test]
        public void AddWantedEdition_LegacyEditionIdWithOtherFormat_Throws()
        {
            var author = new Author { Id = 1, Name = "Test Author" };
            var englishEdition = new Edition { Id = 101, BookId = 20, Title = "English", ForeignEditionId = "eng-1", ReadingFormatId = 3, Monitored = true, Language = "eng" };
            var germanEdition = new Edition { Id = 102, BookId = 20, Title = "German", ForeignEditionId = "ger-1", ReadingFormatId = 2, Monitored = false, Language = "deu" };

            var baseBook = new Book
            {
                Id = 20,
                AuthorId = author.Id,
                Title = "Test Book",
                TitleSlug = "test-book",
                MediaType = BookMediaType.Ebook,
                HardcoverBookId = "hc:1",
                BaseBookId = "hc:1",
                Editions = new List<Edition> { englishEdition, germanEdition }
            };

            var editions = new InMemoryEditionService();
            editions.Seed(baseBook.Id, englishEdition, germanEdition);

            var repo = new InMemoryBookRepository(baseBook);
            var mediaFiles = new StubMediaFileService();

            var sut = new BookService(
                repo,
                editions,
                new StubEventAggregator(),
                new StubAuthorService(author),
                mediaFiles,
                rootFolderService: null,
                seriesBookLinkRepository: null,
                multiCopySeriesService: new StubMultiCopySeriesService(),
                logger: LogManager.GetCurrentClassLogger());

            Assert.Throws<InvalidOperationException>(() => sut.AddWantedEdition(baseBook.Id, germanEdition.Id));
        }

        [Test]
        public void AddWantedEdition_Language_CreatesEbookVariantRow()
        {
            var author = new Author { Id = 1, Name = "Test Author" };
            var englishEdition = new Edition { Id = 101, BookId = 20, Title = "English", ForeignEditionId = "eng-1", ReadingFormatId = 3, Monitored = true, Language = "eng" };
            var germanEdition = new Edition { Id = 102, BookId = 20, Title = "German", ForeignEditionId = "ger-1", ReadingFormatId = 3, Monitored = false, Language = "deu" };

            var baseBook = new Book
            {
                Id = 20,
                AuthorId = author.Id,
                Title = "Test Book",
                TitleSlug = "test-book",
                MediaType = BookMediaType.Ebook,
                HardcoverBookId = "hc:1",
                BaseBookId = "hc:1",
                Editions = new List<Edition> { englishEdition, germanEdition }
            };

            var editions = new InMemoryEditionService();
            editions.Seed(baseBook.Id, englishEdition, germanEdition);

            var repo = new InMemoryBookRepository(baseBook);
            var mediaFiles = new StubMediaFileService();

            var sut = new BookService(
                repo,
                editions,
                new StubEventAggregator(),
                new StubAuthorService(author),
                mediaFiles,
                rootFolderService: null,
                seriesBookLinkRepository: null,
                multiCopySeriesService: new StubMultiCopySeriesService(),
                logger: LogManager.GetCurrentClassLogger());

            var selection = new WantedEditionSelection { Language = "de", MediaType = BookMediaType.Ebook };
            var result = sut.AddWantedEdition(baseBook.Id, selection);

            Assert.Multiple(() =>
            {
                Assert.That(result.Created, Is.True);
                Assert.That(result.Book.Id, Is.Not.EqualTo(baseBook.Id));
                Assert.That(result.Book.MediaType, Is.EqualTo(BookMediaType.Ebook));
                Assert.That(result.Book.BaseBookId, Is.EqualTo("hc:1"));
                Assert.That(result.Book.LanguageCode, Is.EqualTo("deu"));
                Assert.That(result.Book.TitleSlug, Does.Contain("_wanted_ebook_deu_"));

                var newBook = repo.Get(result.Book.Id);
                Assert.That(newBook, Is.Not.Null);

                var insertedRows = repo.All().Count(b => b.BaseBookId == "hc:1");
                Assert.That(insertedRows, Is.EqualTo(2));

                var baseBookStored = repo.Get(baseBook.Id);
                Assert.That(baseBookStored, Is.Not.Null);
            });
        }

        [Test]
        public void AddWantedEdition_Language_ReturnsExistingOnRetry()
        {
            var author = new Author { Id = 1, Name = "Test Author" };
            var englishEdition = new Edition { Id = 101, BookId = 20, Title = "English", ForeignEditionId = "eng-1", ReadingFormatId = 3, Monitored = true, Language = "eng" };
            var germanEdition = new Edition { Id = 102, BookId = 20, Title = "German", ForeignEditionId = "ger-1", ReadingFormatId = 3, Monitored = false, Language = "deu" };

            var baseBook = new Book
            {
                Id = 20,
                AuthorId = author.Id,
                Title = "Test Book",
                TitleSlug = "test-book",
                MediaType = BookMediaType.Ebook,
                HardcoverBookId = "hc:1",
                BaseBookId = "hc:1",
                Editions = new List<Edition> { englishEdition, germanEdition }
            };

            var editions = new InMemoryEditionService();
            editions.Seed(baseBook.Id, englishEdition, germanEdition);

            var repo = new InMemoryBookRepository(baseBook);
            var mediaFiles = new StubMediaFileService();

            var sut = new BookService(
                repo,
                editions,
                new StubEventAggregator(),
                new StubAuthorService(author),
                mediaFiles,
                rootFolderService: null,
                seriesBookLinkRepository: null,
                multiCopySeriesService: new StubMultiCopySeriesService(),
                logger: LogManager.GetCurrentClassLogger());

            var selection = new WantedEditionSelection { Language = "de", MediaType = BookMediaType.Ebook };
            var result1 = sut.AddWantedEdition(baseBook.Id, selection);
            var result2 = sut.AddWantedEdition(baseBook.Id, selection);

            Assert.Multiple(() =>
            {
                Assert.That(result2.Created, Is.False);
                Assert.That(result2.Book.Id, Is.EqualTo(result1.Book.Id));

                var insertedRows = repo.All().Count(b => b.BaseBookId == "hc:1");
                Assert.That(insertedRows, Is.EqualTo(2));
            });
        }

        [Test]
        public void AddWantedEdition_UnknownLanguage422()
        {
            var author = new Author { Id = 1, Name = "Test Author" };
            var englishEdition = new Edition { Id = 101, BookId = 20, Title = "English", ForeignEditionId = "eng-1", ReadingFormatId = 3, Monitored = true, Language = "eng" };

            var baseBook = new Book
            {
                Id = 20,
                AuthorId = author.Id,
                Title = "Test Book",
                TitleSlug = "test-book",
                MediaType = BookMediaType.Ebook,
                HardcoverBookId = "hc:1",
                BaseBookId = "hc:1",
                Editions = new List<Edition> { englishEdition }
            };

            var editions = new InMemoryEditionService();
            editions.Seed(baseBook.Id, englishEdition);

            var repo = new InMemoryBookRepository(baseBook);
            var mediaFiles = new StubMediaFileService();

            var sut = new BookService(
                repo,
                editions,
                new StubEventAggregator(),
                new StubAuthorService(author),
                mediaFiles,
                rootFolderService: null,
                seriesBookLinkRepository: null,
                multiCopySeriesService: new StubMultiCopySeriesService(),
                logger: LogManager.GetCurrentClassLogger());

            var selection = new WantedEditionSelection { Language = "zz-notalanguage", MediaType = BookMediaType.Ebook };

            var ex = Assert.Throws<WantedVersionNotFoundException>(() => sut.AddWantedEdition(baseBook.Id, selection));
            Assert.That(ex.Reason, Is.EqualTo(WantedVersionNotFoundReason.UnknownLanguage));
            Assert.That(ex.Language, Is.EqualTo("zz-notalanguage"));

            var insertedRows = repo.All().Count(b => b.BaseBookId == "hc:1");
            Assert.That(insertedRows, Is.EqualTo(1));
        }

        [Test]
        public void AddWantedEdition_NoEditionOfLanguage422()
        {
            var author = new Author { Id = 1, Name = "Test Author" };
            var englishEdition = new Edition { Id = 101, BookId = 20, Title = "English", ForeignEditionId = "eng-1", ReadingFormatId = 3, Monitored = true, Language = "eng" };

            var baseBook = new Book
            {
                Id = 20,
                AuthorId = author.Id,
                Title = "Test Book",
                TitleSlug = "test-book",
                MediaType = BookMediaType.Ebook,
                HardcoverBookId = "hc:1",
                BaseBookId = "hc:1",
                Editions = new List<Edition> { englishEdition }
            };

            var editions = new InMemoryEditionService();
            editions.Seed(baseBook.Id, englishEdition);

            var repo = new InMemoryBookRepository(baseBook);
            var mediaFiles = new StubMediaFileService();

            var sut = new BookService(
                repo,
                editions,
                new StubEventAggregator(),
                new StubAuthorService(author),
                mediaFiles,
                rootFolderService: null,
                seriesBookLinkRepository: null,
                multiCopySeriesService: new StubMultiCopySeriesService(),
                logger: LogManager.GetCurrentClassLogger());

            var selection = new WantedEditionSelection { Language = "fr", MediaType = BookMediaType.Ebook };

            var ex = Assert.Throws<WantedVersionNotFoundException>(() => sut.AddWantedEdition(baseBook.Id, selection));
            Assert.That(ex.Reason, Is.EqualTo(WantedVersionNotFoundReason.NoEditionInLanguage));
            Assert.That(ex.BookId, Is.EqualTo(baseBook.Id));
            Assert.That(ex.MediaType, Is.EqualTo("Ebook"));
            Assert.That(ex.Language, Is.EqualTo("fr"));
            Assert.That(ex.Message, Does.Contain("language 'fr'"));

            var insertedRows = repo.All().Count(b => b.BaseBookId == "hc:1");
            Assert.That(insertedRows, Is.EqualTo(1));
        }

        private static BookService BuildSut(InMemoryBookRepository repo, InMemoryEditionService editions, Author author)
        {
            return new BookService(
                repo,
                editions,
                new StubEventAggregator(),
                new StubAuthorService(author),
                new StubMediaFileService(),
                rootFolderService: null,
                seriesBookLinkRepository: null,
                multiCopySeriesService: new StubMultiCopySeriesService(),
                logger: LogManager.GetCurrentClassLogger());
        }

        private static Book WorkRow(int id, BookMediaType media, bool monitored, params Edition[] editions)
        {
            return new Book
            {
                Id = id,
                AuthorId = 1,
                Title = "Test Book",
                TitleSlug = media == BookMediaType.Ebook ? "test-book" : "test-book-audio",
                MediaType = media,
                EbookMonitored = media == BookMediaType.Ebook && monitored,
                AudiobookMonitored = media == BookMediaType.Audiobook && monitored,
                Monitored = monitored,
                HardcoverBookId = "hc:1",
                BaseBookId = "hc:1",
                Editions = editions.ToList()
            };
        }

        // R1: the cell equal to the base row's own (media, language) version must not create a duplicate row.
        [Test]
        public void AddWantedEdition_RequestEqualToBaseRowVersion_ReturnsBaseRowWithoutDuplicate()
        {
            var author = new Author { Id = 1, Name = "Test Author" };
            var eng = new Edition { Id = 101, BookId = 20, ForeignEditionId = "eng-1", ReadingFormatId = 3, Monitored = true, Language = "eng" };
            var deu = new Edition { Id = 102, BookId = 20, ForeignEditionId = "ger-1", ReadingFormatId = 3, Monitored = false, Language = "deu" };
            var baseBook = WorkRow(20, BookMediaType.Ebook, true, eng, deu);
            var editions = new InMemoryEditionService();
            editions.Seed(20, eng, deu);
            var repo = new InMemoryBookRepository(baseBook);

            var result = BuildSut(repo, editions, author).AddWantedEdition(20, new WantedEditionSelection { Language = "eng", MediaType = BookMediaType.Ebook });

            Assert.Multiple(() =>
            {
                Assert.That(result.Created, Is.False);
                Assert.That(result.Book.Id, Is.EqualTo(20));
                Assert.That(repo.All().Count(b => b.BaseBookId == "hc:1"), Is.EqualTo(1));
            });
        }

        [Test]
        public void AddWantedEdition_RequestEqualToUnmonitoredBaseRowVersion_MonitorsItAndReportsCreated()
        {
            var author = new Author { Id = 1, Name = "Test Author" };
            var eng = new Edition { Id = 101, BookId = 20, ForeignEditionId = "eng-1", ReadingFormatId = 3, Monitored = true, Language = "eng" };
            var baseBook = WorkRow(20, BookMediaType.Ebook, false, eng);
            var editions = new InMemoryEditionService();
            editions.Seed(20, eng);
            var repo = new InMemoryBookRepository(baseBook);

            var result = BuildSut(repo, editions, author).AddWantedEdition(20, new WantedEditionSelection { Language = "eng", MediaType = BookMediaType.Ebook });

            Assert.Multiple(() =>
            {
                Assert.That(result.Book.Id, Is.EqualTo(20));
                Assert.That(result.Created, Is.True);
                Assert.That(repo.Get(20).EbookMonitored, Is.True);
                Assert.That(repo.All().Count(b => b.BaseBookId == "hc:1"), Is.EqualTo(1));
            });
        }

        // R1 + R3: an ordinary sibling row of the other media already is this version.
        [TestCase("hc:1")]
        [TestCase("another-base-id")]
        public void AddWantedEdition_AudiobookRequestEqualToOrdinarySiblingRow_ReturnsSiblingWithoutDuplicate(string audioBaseId)
        {
            var author = new Author { Id = 1, Name = "Test Author" };
            var ebookEng = new Edition { Id = 101, BookId = 20, ForeignEditionId = "eng-1", ReadingFormatId = 3, Monitored = true, Language = "eng" };
            var audioEng = new Edition { Id = 201, BookId = 21, ForeignEditionId = "a-eng-1", ReadingFormatId = 2, Monitored = true, Language = "eng" };
            var ebook = WorkRow(20, BookMediaType.Ebook, true, ebookEng);
            var audio = WorkRow(21, BookMediaType.Audiobook, true, audioEng);
            audio.BaseBookId = audioBaseId;
            ebook.HardcoverBookId = audio.HardcoverBookId = "hc:1";
            var editions = new InMemoryEditionService();
            editions.Seed(20, ebookEng);
            editions.Seed(21, audioEng);
            var repo = new InMemoryBookRepository(ebook, audio);

            var result = BuildSut(repo, editions, author).AddWantedEdition(20, new WantedEditionSelection { Language = "eng", MediaType = BookMediaType.Audiobook });

            Assert.Multiple(() =>
            {
                Assert.That(result.Created, Is.False);
                Assert.That(result.Book.Id, Is.EqualTo(21));
                Assert.That(repo.All().Count(), Is.EqualTo(2));
            });
        }

        // R3: the requested edition lives on the sibling row of the other media.
        [Test]
        public void AddWantedEdition_CrossMediaRequest_FindsEditionOnSiblingRow()
        {
            var author = new Author { Id = 1, Name = "Test Author" };
            var ebookEng = new Edition { Id = 101, BookId = 20, ForeignEditionId = "eng-1", ReadingFormatId = 3, Monitored = true, Language = "eng" };
            var audioEng = new Edition { Id = 201, BookId = 21, ForeignEditionId = "a-eng-1", ReadingFormatId = 2, Monitored = true, Language = "eng" };
            var audioDeu = new Edition { Id = 202, BookId = 21, ForeignEditionId = "a-deu-1", ReadingFormatId = 2, Monitored = false, Language = "deu" };
            var ebook = WorkRow(20, BookMediaType.Ebook, true, ebookEng);
            var audio = WorkRow(21, BookMediaType.Audiobook, true, audioEng, audioDeu);
            var editions = new InMemoryEditionService();
            editions.Seed(20, ebookEng);
            editions.Seed(21, audioEng, audioDeu);
            var repo = new InMemoryBookRepository(ebook, audio);

            var result = BuildSut(repo, editions, author).AddWantedEdition(20, new WantedEditionSelection { Language = "deu", MediaType = BookMediaType.Audiobook });

            Assert.Multiple(() =>
            {
                Assert.That(result.Created, Is.True);
                Assert.That(result.Book.MediaType, Is.EqualTo(BookMediaType.Audiobook));
                Assert.That(result.Book.LanguageCode, Is.EqualTo("deu"));
                Assert.That(result.Book.TitleSlug, Does.Contain("_wanted_audiobook_deu_"));
                Assert.That(repo.All().Count(b => b.BaseBookId == "hc:1"), Is.EqualTo(3));
            });
        }

        // R5: a language variant row only carries editions of its own language.
        [Test]
        public void AddWantedEdition_Language_ClonesOnlySameLanguageEditions()
        {
            var author = new Author { Id = 1, Name = "Test Author" };
            var eng = new Edition { Id = 101, BookId = 20, ForeignEditionId = "eng-1", ReadingFormatId = 3, Monitored = true, Language = "eng" };
            var deu = new Edition { Id = 102, BookId = 20, ForeignEditionId = "ger-1", ReadingFormatId = 3, Monitored = false, Language = "deu" };
            var deu2 = new Edition { Id = 103, BookId = 20, ForeignEditionId = "ger-2", ReadingFormatId = 3, Monitored = false, Language = "deu" };
            var baseBook = WorkRow(20, BookMediaType.Ebook, true, eng, deu, deu2);
            var editions = new InMemoryEditionService();
            editions.Seed(20, eng, deu, deu2);
            var repo = new InMemoryBookRepository(baseBook);

            var result = BuildSut(repo, editions, author).AddWantedEdition(20, new WantedEditionSelection { Language = "deu", MediaType = BookMediaType.Ebook });

            var cloned = editions.GetEditionsByBook(result.Book.Id);
            Assert.Multiple(() =>
            {
                Assert.That(result.Created, Is.True);
                Assert.That(cloned, Is.Not.Empty);
                Assert.That(cloned.Select(e => e.Language).Distinct(), Is.EqualTo(new[] { "deu" }));
            });
        }
    }
}
