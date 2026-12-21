using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Threading;
using Microsoft.AspNetCore.Mvc;
using NzbDrone.Core.MediaFiles;
using NzbDrone.Core.Parser;
using InventoryBadRequestException = Chaptarr.Http.REST.BadRequestException;

namespace Chaptarr.Api.V1.BookFiles
{
    public partial class BookFileController
    {
        /// <summary>Lists illustrated publications by filename under a registered root.</summary>
        [HttpGet("illustrated")]
        public IllustratedLibraryListing.Inventory GetIllustrated(string rootFolderPath, string type, int limit = 1000, CancellationToken cancellationToken = default, [FromQuery] string[] expectedIssues = null)
        {
            rootFolderPath = RegisteredRoot(rootFolderPath);
            if (limit < 1 || limit > 10000 || (type != "comics" && type != "manga" && type != "magazines"))
            {
                throw new InventoryBadRequestException("A registered rootFolderPath and type comics, manga or magazines are required");
            }

            var expected = (expectedIssues ?? Array.Empty<string>()).Select(value => value.Split('|')).ToArray();
            if (expected.Any(parts => parts.Length != 2 || parts.Any(string.IsNullOrWhiteSpace)))
            {
                throw new InventoryBadRequestException("expectedIssues must contain Series|Issue values");
            }

            var complete = true;
            var matches = InventoryFiles(rootFolderPath, cancellationToken, () => complete = false)
                .Where(path => MediaFileExtensions.TextExtensions.Contains(Path.GetExtension(path)) ||
                    IllustratedLibraryListing.IsExtensionlessBundle(path))
                .Where(path => IllustratedLibraryListing.Classify(Path.Combine(Path.GetFileName(rootFolderPath), Path.GetRelativePath(rootFolderPath, path))) == type)
                .OrderBy(path => path, StringComparer.Ordinal)
                .ToList();
            complete &= matches.Count <= limit;
            var entries = matches.Take(limit)
                .Select(path => IllustratedLibraryListing.List(Path.GetRelativePath(rootFolderPath, path), type)).ToList();
            var missing = IllustratedLibraryListing.MissingIssues(expected.Where(_ => complete).Select(parts => (parts[0], parts[1])), entries.Where(entry => entry.Series != null && entry.Issue != null).Select(entry => (entry.Series, entry.Issue)));
            return new IllustratedLibraryListing.Inventory(entries, missing.Select(issue => new IllustratedLibraryListing.IssueIdentity(issue.Series, issue.Issue)).ToList());
        }

        private IEnumerable<string> InventoryFiles(string root, CancellationToken cancellationToken, Action markPartial)
        {
            var pending = new Stack<string>();
            pending.Push(root);
            var budget = 10000;
            while (pending.Count > 0 && budget > 0)
            {
                cancellationToken.ThrowIfCancellationRequested();
                IEnumerator<FileSystemInfo> iterator;
                try
                {
                    iterator = new DirectoryInfo(pending.Pop()).EnumerateFileSystemInfos("*", new EnumerationOptions
                    {
                        AttributesToSkip = FileAttributes.ReparsePoint,
                        IgnoreInaccessible = false
                    }).GetEnumerator();
                }
                catch (Exception ex) when (ex is IOException || ex is UnauthorizedAccessException)
                {
                    _logger.Warn(ex, "Skipping unreadable inventory directory");
                    markPartial();
                    continue;
                }

                using (iterator)
                {
                    while (budget-- > 0)
                    {
                        cancellationToken.ThrowIfCancellationRequested();
                        FileSystemInfo entry;
                        try
                        {
                            if (!iterator.MoveNext())
                            {
                                break;
                            }

                            entry = iterator.Current;
                            if ((entry.Attributes & FileAttributes.ReparsePoint) != 0)
                            {
                                continue;
                            }

                            if ((entry.Attributes & FileAttributes.Directory) != 0)
                            {
                                if (!entry.Name.StartsWith(".", StringComparison.Ordinal))
                                {
                                    pending.Push(entry.FullName);
                                }

                                continue;
                            }
                        }
                        catch (Exception ex) when (ex is IOException || ex is UnauthorizedAccessException)
                        {
                            _logger.Warn(ex, "Skipping unreadable inventory directory");
                            markPartial();
                            break;
                        }

                        yield return entry.FullName;
                    }
                }
            }

            if (budget <= 0)
            {
                markPartial();
                _logger.Warn("Illustrated inventory scan capped at 10000 entries; listing may be partial");
            }
        }

        private static StringComparison PathComparison => OperatingSystem.IsWindows() ? StringComparison.OrdinalIgnoreCase : StringComparison.Ordinal;

        private string RegisteredRoot(string path)
        {
            string full;
            try
            {
                full = CanonicalPath(path);
            }
            catch (Exception ex) when (ex is ArgumentException || ex is NotSupportedException || ex is IOException || ex is UnauthorizedAccessException)
            {
                throw new InventoryBadRequestException("Invalid rootFolderPath");
            }

            foreach (var root in _rootFolderService.All())
            {
                try
                {
                    if (string.Equals(CanonicalPath(root.Path), full, PathComparison))
                    {
                        return full;
                    }
                }
                catch (Exception ex) when (ex is ArgumentException || ex is NotSupportedException || ex is IOException || ex is UnauthorizedAccessException)
                {
                    _logger.Warn(ex, "Skipping invalid registered inventory root");
                }
            }

            throw new InventoryBadRequestException("A registered rootFolderPath is required");
        }

        private static bool IsUnderRoot(string path, string root)
        {
            try
            {
                return IsCanonicalDescendant(CanonicalPath(path), root);
            }
            catch (Exception ex) when (ex is ArgumentException || ex is NotSupportedException || ex is IOException || ex is UnauthorizedAccessException)
            {
                return false;
            }
        }

        private static bool IsCanonicalDescendant(string path, string root)
        {
            return path.StartsWith(root.TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar, PathComparison);
        }

        private static string CanonicalPath(string path)
        {
            var resolved = ResolveRealPath(Path.GetFullPath(path));
            if (resolved == null)
            {
                throw new IOException("Unable to resolve the library path");
            }

            return Path.TrimEndingDirectorySeparator(resolved);
        }
    }
}
