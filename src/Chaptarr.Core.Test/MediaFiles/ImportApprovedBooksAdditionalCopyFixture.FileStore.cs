using System;
using System.Collections.Generic;
using System.Linq;
using NzbDrone.Common.Extensions;
using NzbDrone.Core.MediaFiles;
using NzbDrone.Core.MediaFiles.BookImport;

namespace Chaptarr.Core.Test.MediaFiles
{
    public partial class ImportApprovedBooksAdditionalCopyFixture
    {
        private sealed class StubMediaFileService : IMediaFileService
        {
            public List<BookFile> GetFilesByBooksForDisplay(List<int> bookIds) => GetFilesByBooks(bookIds);
            public List<BookFile> FilesByBook { get; } = new();
            public Dictionary<string, BookFile> FilesByPath { get; } = new(StringComparer.OrdinalIgnoreCase);
            public List<(BookFile File, DeleteMediaFileReason Reason)> DeletedFiles { get; } = new();
            public List<BookFile> UpdatedFiles { get; } = new();
            public bool AllowUpdates { get; set; }
            public bool ThrowOnReplace { get; set; }
            public Action BeforeReplace { get; set; }
            public int ReplaceCalls { get; private set; }

            public System.Action AfterAdd { get; set; }

            public BookFile Add(BookFile bookFile)
            {
                AddMany(new List<BookFile> { bookFile });
                AfterAdd?.Invoke();
                return bookFile;
            }
            public void AddMany(List<BookFile> bookFiles)
            {
                foreach (var bookFile in bookFiles)
                {
                    if (bookFile.Id <= 0)
                    {
                        bookFile.Id = FilesByBook.Select(f => f.Id).DefaultIfEmpty(1000).Max() + 1;
                    }

                    FilesByBook.Add(bookFile);
                    if (!string.IsNullOrWhiteSpace(bookFile.Path))
                    {
                        FilesByPath[bookFile.Path] = bookFile;
                    }
                }
            }
            public void Update(BookFile bookFile)
            {
                if (!AllowUpdates)
                {
                    throw new NotImplementedException();
                }

                UpdatedFiles.Add(bookFile);
                var existingIndex = FilesByBook.FindIndex(file => file.Id == bookFile.Id);
                if (existingIndex >= 0)
                {
                    FilesByPath.Remove(FilesByBook[existingIndex].Path);
                    FilesByBook[existingIndex] = bookFile;
                }

                FilesByPath[bookFile.Path] = bookFile;
            }

            public void Update(List<BookFile> bookFiles)
            {
                foreach (var bookFile in bookFiles ?? new List<BookFile>())
                {
                    Update(bookFile);
                }
            }
            public void ReplaceMany(List<BookFile> bookFiles, List<BookFile> replacedFiles, DeleteMediaFileReason reason)
            {
                ReplaceCalls++;
                BeforeReplace?.Invoke();
                if (ThrowOnReplace)
                {
                    throw new InvalidOperationException("synthetic atomic replacement failure");
                }

                foreach (var replacedFile in replacedFiles ?? new List<BookFile>())
                {
                    Delete(replacedFile, reason);
                }

                foreach (var file in bookFiles ?? new List<BookFile>())
                {
                    if (file.Id > 0)
                    {
                        Update(file);
                    }
                    else
                    {
                        Add(file);
                    }
                }
            }
            public void Delete(BookFile bookFile, DeleteMediaFileReason reason)
            {
                DeletedFiles.Add((bookFile, reason));

                // The repository deletes by Id, so a row reused by another object is still removed.
                var index = bookFile.Id > 0 ? FilesByBook.FindIndex(file => file.Id == bookFile.Id) : FilesByBook.IndexOf(bookFile);
                if (index >= 0)
                {
                    FilesByPath.Remove(FilesByBook[index].Path);
                    FilesByBook.RemoveAt(index);
                }
                else
                {
                    FilesByPath.Remove(bookFile.Path);
                }
            }
            public void DeleteMany(List<BookFile> bookFiles, DeleteMediaFileReason reason) => throw new NotImplementedException();
            public List<System.IO.Abstractions.IFileInfo> FilterUnchangedFiles(List<System.IO.Abstractions.IFileInfo> files, FilterFilesType filter) => throw new NotImplementedException();
            public List<BookFile> GetFilesByAuthor(int authorId) =>
                FilesByBook.Where(file => file.Edition?.Book?.AuthorId == authorId).ToList();
            public List<BookFile> GetFilesByBook(int bookId) => FilesByBook.Where(f => f.Edition?.BookId == bookId || f.EditionId == bookId || f.Edition?.Book?.Id == bookId).ToList();
            public List<BookFile> GetFilesByBooks(List<int> bookIds) => throw new NotImplementedException();
            public List<BookFile> GetFilesByEdition(int editionId) => throw new NotImplementedException();
            public List<BookFile> GetUnmappedFiles() => throw new NotImplementedException();
            public BookFile Get(int id) => throw new NotImplementedException();
            public List<BookFile> Get(IEnumerable<int> ids) => throw new NotImplementedException();
            public List<BookFile> GetFilesWithBasePath(string path) => throw new NotImplementedException();
            public List<BookFile> GetFilesWithBasePath(string path, string mediaType) =>
                FilesByBook.Where(file => path.IsParentPath(file.Path) && (mediaType == null || mediaType == file.MediaType)).ToList();
            public List<BookFile> GetFileWithPath(List<string> path) => throw new NotImplementedException();
            public BookFile GetFileWithPath(string path) => FilesByPath.TryGetValue(path, out var file) ? file : null;
            public void UpdateMediaInfo(List<BookFile> bookFiles) => throw new NotImplementedException();
            public List<BookFile> GetFilesByAuthorAndMediaType(int authorId, string mediaType) => throw new NotImplementedException();
        }

    }
}
