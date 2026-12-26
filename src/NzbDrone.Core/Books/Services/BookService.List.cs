using System;
using System.Collections.Generic;
using System.Linq;
using NzbDrone.Core.Datastore;
using NzbDrone.Core.MediaFiles;
using NzbDrone.Core.MetadataSource;

namespace NzbDrone.Core.Books
{
    public partial interface IBookService
    {
        List<BookListRow> GetDisplayListRows(int? authorId, BookMediaType? mediaType, bool includeFilePresence) => throw new NotImplementedException();
        List<BookListRow> GetProviderRouteRows(string provider, string providerId, BookMediaType? mediaType) => throw new NotImplementedException();
        List<BookListRow> GetRequestedListRows(List<int> ids) => throw new NotImplementedException();
        List<Book> GetAuthorDisplayChunk(List<int> ids) => throw new NotImplementedException();
        IEnumerable<Book> ReadBookRouteCandidates() => throw new NotImplementedException();
    }

    public partial class BookService
    {
        public List<BookListRow> GetDisplayListRows(int? authorId, BookMediaType? mediaType, bool includeFilePresence)
        {
            return mediaType.HasValue && !HasRootFolderForMediaType(mediaType.Value)
                ? new List<BookListRow>()
                : _bookRepository.GetDisplayListRows(authorId, mediaType, includeFilePresence);
        }

        public List<BookListRow> GetRequestedListRows(List<int> ids)
        {
            var rows = ReadStrictListRows(ids);
            foreach (var authorId in rows.Select(row => row.AuthorId).Where(id => id > 0).Distinct())
            {
                _authorService.GetAuthor(authorId);
            }

            return rows;
        }

        public List<BookListRow> GetProviderRouteRows(string provider, string providerId, BookMediaType? mediaType)
        {
            var canonical = ProviderIdHelper.Canonicalize(providerId, provider);
            var workRows = _bookRepository.GetProviderRouteRows(provider, canonical);
            var editionIds = FindBookIdsByEditionProviderId(provider, ProviderIdHelper.StripPrefix(canonical));
            var aliasIds = FindBookIdsByProviderAlias(canonical);
            return workRows.Concat(ReadStrictListRows(editionIds)).Concat(ReadStrictListRows(aliasIds))
                .Where(row => !mediaType.HasValue || row.MediaType == mediaType.Value)
                .DistinctBy(row => row.Id).ToList();
        }

        private List<BookListRow> ReadStrictListRows(List<int> ids)
        {
            var uniqueIds = ids.Distinct().ToList();
            var rows = _bookRepository.GetRequestedListRows(uniqueIds);
            if (rows.Count != uniqueIds.Count)
            {
                throw new ApplicationException($"Expected query to return {uniqueIds.Count} rows but returned {rows.Count}");
            }

            return rows;
        }

        public List<Book> GetAuthorDisplayChunk(List<int> ids)
        {
            var booksById = _bookRepository.FindExisting(ids).ToDictionary(book => book.Id);
            var books = ids.Where(booksById.ContainsKey).Select(id => booksById[id]).ToList();
            PopulateDisplayEditions(books, includeFiles: true, mediaType: null);
            return books;
        }

        public IEnumerable<Book> ReadBookRouteCandidates() => _bookRepository.ReadBookRouteCandidates();

        private void PopulateDisplayEditions(List<Book> books, bool includeFiles, BookMediaType? mediaType)
        {
            if (books.Count == 0)
            {
                return;
            }

            var bookIds = books.Select(book => book.Id).Distinct().ToList();
            var bookIdSet = bookIds.ToHashSet();
            // The lean index needs monitored editions only. Author rows use all editions
            // and display files for narrator choices and file-backed availability.
            var editions = includeFiles
                ? _editionService.GetEditionsByBook(bookIds)
                : _editionService.GetMonitoredEditionsForBookList(mediaType).Where(edition => edition != null && bookIdSet.Contains(edition.BookId)).ToList();
            var editionsByBook = editions.ToLookup(edition => edition.BookId);
            var files = includeFiles ? _mediaFileService.GetFilesByBooksForDisplay(bookIds) : null;
            var filesByEdition = (files ?? new List<BookFile>()).ToLookup(file => file.EditionId);

            foreach (var book in books)
            {
                book.BookFiles = new List<BookFile>();
                book.Editions = editionsByBook[book.Id].ToList();
                foreach (var edition in book.Editions)
                {
                    var editionFiles = filesByEdition[edition.Id];
                    edition.BookFiles = editionFiles.Any() ? editionFiles.ToList() : null;
                    book.BookFiles.AddRange(editionFiles);
                }
            }
        }
    }
}
