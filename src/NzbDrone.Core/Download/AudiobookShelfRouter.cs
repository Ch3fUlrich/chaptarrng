using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.Json;
using System.Text.RegularExpressions;
using NLog;
using NzbDrone.Common.Disk;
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
        private readonly IMediaFileService _mediaFiles;
        private readonly ConcurrentDictionary<int, byte> _warnedMissingIds = new();

        private readonly ConcurrentDictionary<string, byte> _warnedMissingTags = new(StringComparer.OrdinalIgnoreCase);

        public AudiobookShelfRouter(IConfigService config, IRootFolderService roots, ITagRepository tags, Logger logger,
            IMediaFileService mediaFiles = null)
        {
            _config = config;
            _roots = roots;
            _tags = tags;
            _logger = logger;
            _mediaFiles = mediaFiles;
        }

        public AudiobookShelfRouting GetRouting()
        {
            if (_config.AudiobookShelfRoutingMode == AudiobookShelfRoutingMode.Off)
            {
                return null;
            }

            var ids = (_config.AudiobookShelfRootFolderIds ?? "").Split(',')
                .Select(id => int.TryParse(id, out var value) ? value : 0).Where(id => id > 0).ToHashSet();
            var shelves = ids.Count == 0 ? new List<RootFolder>() : _roots.All().Where(root => root != null && ids.Contains(root.Id)).ToList();
            foreach (var missing in ids.Except(shelves.Select(root => root.Id)))
            {
                if (_warnedMissingIds.TryAdd(missing, 0))
                {
                    _logger.Warn("[shelf-routing] Configured shelf root ID {0} does not exist.", missing);
                }
            }

            var tags = _tags.All();
            var germanLabel = _config.AudiobookShelfGermanTag;
            var kidsLabel = _config.AudiobookShelfKidsTag;
            var germanTag = ResolveTag(tags, germanLabel);
            var kidsTag = ResolveTag(tags, kidsLabel);
            if ((!string.IsNullOrWhiteSpace(germanLabel) && germanTag == null) ||
                (!string.IsNullOrWhiteSpace(kidsLabel) && kidsTag == null))
            {
                // An unresolved label cannot classify a shelf by the absence of that tag.
                shelves.Clear();
            }

            return new AudiobookShelfRouting(shelves, germanTag, kidsTag,
                _config.AudiobookShelfKidsGenrePattern, _config.AudiobookShelfKidsTitlePattern, _mediaFiles);
        }

        private int? ResolveTag(IEnumerable<Tag> tags, string label)
        {
            if (string.IsNullOrWhiteSpace(label))
            {
                return null;
            }

            var name = label.Trim();
            var id = tags?.FirstOrDefault(tag => string.Equals(tag?.Label, name, StringComparison.OrdinalIgnoreCase))?.Id;
            if (id == null && _warnedMissingTags.TryAdd(name, 0))
            {
                _logger.Warn("[shelf-routing] Configured shelf tag '{0}' does not exist.", name);
            }

            return id;
        }
    }

    public sealed record AudiobookShelfDecision(RootFolder Shelf, string Language, string Audience, string Source, string UndecidedReason = null)
    {
        public string Destination => Shelf?.Path ?? $"undecided:{UndecidedReason}";

        // Protocol and URI-escaped indexer are batch-detail tokens. The default JSON
        // encoder escapes non-ASCII and HTML-sensitive characters in the shelf token.
        // JSON-decode it before checking "undecided:" and URI-decoding the reason.
        public string GrabSuffix(RemoteBook remote, bool includeRelease = false)
        {
            var batchRelease = includeRelease ? remote?.Release : null;
            var indexer = string.IsNullOrWhiteSpace(batchRelease?.Indexer) ? "unknown" : batchRelease.Indexer;
            var batch = batchRelease == null ? "" :
                $" protocol={batchRelease.DownloadProtocol.ToString().ToLowerInvariant()} indexer={Uri.EscapeDataString(indexer)}";
            var shelf = Shelf?.Path ?? $"undecided:{Uri.EscapeDataString(UndecidedReason ?? "")}";
            var books = remote?.Books?.Where(book => book != null).Select(book => book.Id) ?? Enumerable.Empty<int>();
            return $" lang={Language} audience={Audience} src={Source}{batch} author={remote?.Author?.Id ?? 0} book={string.Join(",", books)} shelf={JsonSerializer.Serialize(shelf)}";
        }
    }

    // One snapshot and at most one warning per grab or import batch.
    internal sealed class AudiobookShelfRoutingBatch(IAudiobookShelfRouter router, Logger logger)
    {
        private readonly Lazy<AudiobookShelfRouting> _routing = new(() => router?.GetRouting());
        private bool _warned;

        public AudiobookShelfRouting Routing => _routing.Value;

        public (string Log, string Detail) GrabSuffixes(RemoteBook remote, bool includeDetail = false)
        {
            return Try(() =>
            {
                var shelf = Routing?.DecideGrab(remote);
                return (shelf?.GrabSuffix(remote), includeDetail ? shelf?.GrabSuffix(remote, includeRelease: true) : null);
            });
        }

        public void Try(Action evaluate)
        {
            Try(() =>
            {
                evaluate();
                return true;
            });
        }

        public T Try<T>(Func<T> evaluate)
        {
            try
            {
                return evaluate();
            }
            catch (Exception ex)
            {
                if (!_warned)
                {
                    _warned = true;
                    logger.Warn(ex, "[shelf-routing] Audiobook shelf routing failed.");
                }

                return default;
            }
        }
    }

    public sealed partial class AudiobookShelfRouting
    {
        public const string DefaultKidsGenrePattern = @"\b(?:children|kids|juvenile|middle[ -]grade|picture[ -]books?|kinderbuch|kinderbücher|kinder\s*-\s*und\s+jugend(?:buch|bücher)?|jugendbuch|jugendbücher)\b";

        private readonly List<AudiobookShelfDecision> _shelves;
        private readonly AudiobookShelfAudience _audience;

        internal AudiobookShelfRouting(IEnumerable<RootFolder> shelves, int? germanTag, int? kidsTag, string genrePattern, string titlePattern,
            IMediaFileService mediaFiles = null)
        {
            _shelves = shelves.Where(root => IsUsablePath(root?.Path))
                .OrderByDescending(root => root.Path.Length).ThenBy(root => root.Id)
                .Select(root => new AudiobookShelfDecision(root, HasTag(root, germanTag) ? "de" : "en", HasTag(root, kidsTag) ? "kids" : "adult", "existing-file"))
                .ToList();
            _audience = new AudiobookShelfAudience(_shelves, kidsTag, CreatePattern(genrePattern), CreatePattern(titlePattern), mediaFiles);
        }

        // All inputs are in-memory evidence. Existing files must belong to this exact book row.
        public AudiobookShelfDecision Decide(Book book, Edition edition, Author author, IReadOnlyCollection<string> releaseLanguages, IReadOnlyCollection<BookFile> existingFiles)
        {
            if (book == null)
            {
                return null;
            }

            var existing = _audience.GetBookShelves(existingFiles);
            var (language, source) = GetLanguage(book, edition, releaseLanguages);
            if (existing.Count > 1)
            {
                return new AudiobookShelfDecision(null, language, "?", source, "multiple existing shelves");
            }

            var pinned = existing.FirstOrDefault();
            var audience = _audience.Decide(book, author, pinned);
            if (language == "?" && pinned == null)
            {
                return new AudiobookShelfDecision(null, language, audience, source, "language");
            }

            if (audience == "?")
            {
                return new AudiobookShelfDecision(null, language, audience, source, "audience");
            }

            if (pinned != null)
            {
                return pinned.Audience == audience
                    ? pinned
                    : new AudiobookShelfDecision(null, language, audience, source, "audience conflicts with existing shelf");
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
            var audiobooks = remote?.Books?.Where(book => book?.MediaType == BookMediaType.Audiobook).ToList();
            if (audiobooks == null || audiobooks.Count == 0 ||
                QualityMediaTypeHelper.GetKnownMediaType(remote.ParsedBookInfo?.Quality?.Quality) == BookMediaType.Ebook)
            {
                return null;
            }

            var match = remote.SearchCriteriaMatch;
            var book = audiobooks.Count == 1 ? audiobooks[0] :
                match?.IsMatch == true ? audiobooks.Find(candidate => candidate.Id == match.Book?.Id) : null;
            if (book == null)
            {
                return new AudiobookShelfDecision(null, "?", "?", "unknown", "multiple books");
            }

            var edition = book.Editions?.FirstOrDefault(candidate => candidate?.Monitored == true);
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

        internal static bool IsUsablePath(string path) =>
            path.IsPathValid(PathValidationType.CurrentOs) && Path.IsPathFullyQualified(path);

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

    }
}
