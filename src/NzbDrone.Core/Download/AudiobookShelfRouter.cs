using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Linq;
using System.Text.Json;
using System.Text.RegularExpressions;
using NLog;
using NzbDrone.Common.Extensions;
using NzbDrone.Core.Books;
using NzbDrone.Core.Configuration;
using NzbDrone.Core.DecisionEngine.Specifications;
using NzbDrone.Core.MediaFiles;
using NzbDrone.Core.Parser.Model;
using NzbDrone.Core.Qualities;
using NzbDrone.Core.RootFolders;
using NzbDrone.Core.Tags;

namespace NzbDrone.Core.Download
{
    public interface IAudiobookShelfRouter
    {
        // Snapshot the configured shelves once per batch. A null snapshot means routing is Off.
        AudiobookShelfRouting GetRouting();
    }

    public class AudiobookShelfRouter : IAudiobookShelfRouter
    {
        private readonly IConfigService _config;
        private readonly IRootFolderService _roots;
        private readonly ITagRepository _tags;
        private readonly Logger _logger;
        private readonly ConcurrentDictionary<int, byte> _warnedMissingIds = new();

        public AudiobookShelfRouter(IConfigService config, IRootFolderService roots, ITagRepository tags, Logger logger)
        {
            _config = config;
            _roots = roots;
            _tags = tags;
            _logger = logger;
        }

        public AudiobookShelfRouting GetRouting()
        {
            if (_config.AudiobookShelfRoutingMode == AudiobookShelfRoutingMode.Off)
            {
                return null;
            }

            var ids = (_config.AudiobookShelfRootFolderIds ?? "").Split(',')
                .Select(id => int.TryParse(id, out var value) ? value : 0).Where(id => id > 0).ToHashSet();
            var shelves = ids.Count == 0 ? new List<RootFolder>() : _roots.All().Where(root => ids.Contains(root.Id)).ToList();
            foreach (var missing in ids.Except(shelves.Select(root => root.Id)))
            {
                if (_warnedMissingIds.TryAdd(missing, 0))
                {
                    _logger.Warn("[shelf-routing] Configured shelf root ID {0} does not exist.", missing);
                }
            }

            var tags = _tags.All();
            int? TagId(string label) => tags.FirstOrDefault(tag => string.Equals(tag.Label, label?.Trim(), StringComparison.OrdinalIgnoreCase))?.Id;

            return new AudiobookShelfRouting(shelves, TagId(_config.AudiobookShelfGermanTag), TagId(_config.AudiobookShelfKidsTag),
                _config.AudiobookShelfKidsGenrePattern, _config.AudiobookShelfKidsTitlePattern);
        }
    }

    public sealed record AudiobookShelfDecision(RootFolder Shelf, string Language, string Audience, string Source, string UndecidedReason = null)
    {
        public string Destination => Shelf?.Path ?? $"undecided:{UndecidedReason}";

        // The comparison tool reads space-delimited key=value tokens. Indexer names and
        // undecided reasons are URI-escaped. The final shelf token is a JSON string.
        public string GrabSuffix(RemoteBook remote, bool includeRelease = false)
        {
            var batchRelease = includeRelease ? remote.Release : null;
            var batch = batchRelease == null ? "" :
                $" protocol={batchRelease.DownloadProtocol.ToString().ToLowerInvariant()} indexer={Uri.EscapeDataString(batchRelease.Indexer ?? "unknown")}";
            var shelf = Shelf?.Path ?? $"undecided:{Uri.EscapeDataString(UndecidedReason)}";
            return $" lang={Language} audience={Audience} src={Source}{batch} author={remote.Author?.Id ?? 0} book={string.Join(",", remote.Books.Select(book => book.Id))} shelf={JsonSerializer.Serialize(shelf)}";
        }
    }

    public sealed class AudiobookShelfRouting
    {
        public const string DefaultKidsGenrePattern = @"\b(?:children|kids|juvenile|middle[ -]grade|picture[ -]books?|kinderbuch|kinderbücher|kinder\s*-\s*und\s+jugend(?:buch|bücher)?|jugendbuch|jugendbücher)\b";

        private readonly List<AudiobookShelfDecision> _shelves;
        private readonly int? _kidsTag;
        private readonly Regex _genrePattern;
        private readonly Regex _titlePattern;

        internal AudiobookShelfRouting(IEnumerable<RootFolder> shelves, int? germanTag, int? kidsTag, string genrePattern, string titlePattern)
        {
            _shelves = shelves.OrderByDescending(root => root.Path.Length).ThenBy(root => root.Id)
                .Select(root => new AudiobookShelfDecision(root, HasTag(root, germanTag) ? "de" : "en", HasTag(root, kidsTag) ? "kids" : "adult", "existing-file"))
                .ToList();
            _kidsTag = kidsTag;
            _genrePattern = CreatePattern(genrePattern);
            _titlePattern = CreatePattern(titlePattern);
        }

        // All inputs are in-memory evidence. Existing files must belong to this exact book row.
        public AudiobookShelfDecision Decide(Book book, Edition edition, Author author, IReadOnlyCollection<string> releaseLanguages, IReadOnlyCollection<BookFile> existingFiles)
        {
            // Prefer the most specific root for nested shelves. Root ID breaks ties for existing copies.
            var existing = _shelves.FirstOrDefault(shelf => existingFiles?.Any(file => file.MediaType == "audiobook" &&
                !string.IsNullOrWhiteSpace(file.Path) && shelf.Shelf.Path.IsParentPath(file.Path)) == true);
            if (existing != null)
            {
                return existing;
            }

            var kids = (_kidsTag is int id && (author?.Tags?.Contains(id) == true || author?.AudiobookTags?.Contains(id) == true)) ||
                book.Genres?.Any(genre => Matches(_genrePattern, genre)) == true || Matches(_titlePattern, $"{book.Title} {book.SeriesName}");
            var audience = kids ? "kids" : "adult";
            var (language, source) = GetLanguage(book, edition, releaseLanguages);
            if (language == "?")
            {
                return new AudiobookShelfDecision(null, language, audience, source, "language");
            }

            var matches = _shelves.Where(shelf => shelf.Language == language && shelf.Audience == audience).Take(2).ToList();
            return matches.Count switch
            {
                1 => matches[0] with { Source = source },
                0 => new AudiobookShelfDecision(null, language, audience, source, $"no shelf root for {language}/{audience}"),
                _ => new AudiobookShelfDecision(null, language, audience, source, "ambiguous shelf roots")
            };
        }

        internal string GetDestinationConflict(AudiobookShelfDecision decision)
        {
            var path = decision.Shelf.Path;
            return _shelves.Any(other => !ReferenceEquals(other.Shelf, decision.Shelf) &&
                (path.PathEquals(other.Shelf.Path) || path.IsParentPath(other.Shelf.Path) || other.Shelf.Path.IsParentPath(path)))
                ? "overlapping shelf roots"
                : null;
        }

        public AudiobookShelfDecision DecideGrab(RemoteBook remote)
        {
            var audiobooks = remote.Books.Where(book => book.MediaType == BookMediaType.Audiobook).ToList();
            if (audiobooks.Count == 0 ||
                QualityMediaTypeHelper.GetKnownMediaType(remote.ParsedBookInfo?.Quality?.Quality) == BookMediaType.Ebook)
            {
                return null;
            }

            var match = remote.SearchCriteriaMatch;
            var book = audiobooks.Count == 1 ? audiobooks[0] :
                match?.IsMatch == true ? audiobooks.Find(candidate => candidate.Id == match.Book?.Id) : null;
            if (book == null)
            {
                return new AudiobookShelfDecision(null, "?", "adult", "unknown", "multiple books");
            }

            var edition = book.Editions?.FirstOrDefault(candidate => candidate.Monitored);
            return Decide(book, edition, remote.Author, ReleaseLanguageSpecification.GetDetectedReleaseLanguages(remote), book.BookFiles);
        }

        private static (string Language, string Source) GetLanguage(Book book, Edition edition, IReadOnlyCollection<string> releaseLanguages)
        {
            if (book.IsWantedVariantRow() && !string.IsNullOrWhiteSpace(book.LanguageCode))
            {
                return (Normalize(book.LanguageCode), "wanted-version");
            }

            if (!string.IsNullOrWhiteSpace(edition?.Language))
            {
                return (Normalize(edition.Language), "edition");
            }

            if (releaseLanguages?.Count > 0)
            {
                var codes = releaseLanguages.Select(Normalize).Distinct().Take(2).ToList();
                return (codes.Count == 1 ? codes[0] : "?", "release");
            }

            var metadata = string.IsNullOrWhiteSpace(book.LanguageCode) ? book.LanguageName : book.LanguageCode;
            return (Normalize(metadata), string.IsNullOrWhiteSpace(metadata) ? "unknown" : "metadata");
        }

        private static string Normalize(string language) => language?.Trim().ToLowerInvariant() switch
        {
            "de" or "deu" or "ger" or "german" or "deutsch" => "de",
            "en" or "eng" or "english" => "en",
            _ => "?"
        };

        private static bool HasTag(RootFolder root, int? tag) => tag is int id &&
            (root.DefaultTags?.Contains(id) == true || root.GetAudiobookSettings()?.Tags?.Contains(id) == true);

        public static bool IsValidPattern(string pattern) => string.IsNullOrWhiteSpace(pattern) || CreatePattern(pattern) != null;

        private static Regex CreatePattern(string pattern)
        {
            try
            {
                return string.IsNullOrWhiteSpace(pattern) ? null :
                    new Regex(pattern, RegexOptions.IgnoreCase | RegexOptions.CultureInvariant, TimeSpan.FromMilliseconds(50));
            }
            catch (ArgumentException)
            {
                return null;
            }
        }

        private static bool Matches(Regex regex, string value)
        {
            try
            {
                return regex != null && value != null && regex.IsMatch(value);
            }
            catch (RegexMatchTimeoutException)
            {
                return false;
            }
        }
    }
}
