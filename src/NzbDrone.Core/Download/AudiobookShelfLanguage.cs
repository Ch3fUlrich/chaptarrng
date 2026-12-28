using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using NzbDrone.Core.Books;
using NzbDrone.Core.DecisionEngine.Specifications;
using NzbDrone.Core.Indexers;
using NzbDrone.Core.Parser.Model;

namespace NzbDrone.Core.Download
{
    internal static class AudiobookShelfLanguage
    {
        private static readonly HashSet<string> LanguageTagNames = new(StringComparer.OrdinalIgnoreCase)
        {
            "LANGUAGE", "LANG", "TLAN", "©lan", "----:com.apple.iTunes:LANGUAGE"
        };

        public static (string Language, string Source) Decide(Book book, Edition edition, IReadOnlyCollection<string> detected)
        {
            var wanted = book.IsWantedVariantRow() ? book.LanguageCode : null;
            var editionLanguage = edition?.Language;
            if (detected?.Count > 0)
            {
                var languages = detected.Select(Normalize).Distinct().Take(2).ToList();
                if (languages.Count != 1)
                {
                    return ("?", "language conflict");
                }

                var language = languages[0];
                if (language != "?" &&
                    ((!string.IsNullOrWhiteSpace(editionLanguage) && Normalize(editionLanguage) != language) ||
                     (!string.IsNullOrWhiteSpace(wanted) && Normalize(wanted) != language)))
                {
                    return ("?", "language conflict");
                }

                return (language, "release");
            }

            if (!string.IsNullOrWhiteSpace(wanted))
            {
                return (Normalize(wanted), "wanted-version");
            }

            if (!string.IsNullOrWhiteSpace(editionLanguage))
            {
                return (Normalize(editionLanguage), "edition");
            }

            var metadata = string.IsNullOrWhiteSpace(book.LanguageCode) ? book.LanguageName : book.LanguageCode;
            return (Normalize(metadata), string.IsNullOrWhiteSpace(metadata) ? "unknown" : "metadata");
        }

        public static IReadOnlyCollection<string> ForImport(IEnumerable<LocalBook> files, Book book, Author author)
        {
            var detected = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            foreach (var file in files)
            {
                detected.UnionWith(file.DetectedReleaseLanguages ?? Array.Empty<string>());
                foreach (var (key, values) in file.RawTags?.AllTags ?? new Dictionary<string, List<string>>())
                {
                    if (values != null && LanguageTagNames.Contains(key))
                    {
                        detected.UnionWith(values.Where(value => value != null)
                            .SelectMany(value => value.Split(new[] { ',', ';', '/', '\0' }, StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries))
                            .Where(value => !value.Equals("und", StringComparison.OrdinalIgnoreCase) &&
                                !value.Equals("unknown", StringComparison.OrdinalIgnoreCase)));
                    }
                }

                foreach (var (title, parsed) in new[]
                {
                    (file.DetectedReleaseLanguages?.Count > 0 ? null : file.DownloadClientBookInfo?.ReleaseTitle, file.DownloadClientBookInfo),
                    (file.FolderTrackInfo?.ReleaseTitle, file.FolderTrackInfo),
                    (Path.GetFileName(file.Path), (ParsedBookInfo)null)
                })
                {
                    if (!string.IsNullOrWhiteSpace(title))
                    {
                        detected.UnionWith(ReleaseLanguageSpecification.GetDetectedReleaseLanguages(new RemoteBook
                        {
                            Author = author,
                            Books = new List<Book> { book },
                            ParsedBookInfo = parsed,
                            Release = new ReleaseInfo { Title = title }
                        }));
                    }
                }
            }

            return detected;
        }

        private static string Normalize(string language) => language?.Trim().ToLowerInvariant().Split('-', '_')[0] switch
        {
            "de" or "deu" or "ger" or "german" or "deutsch" => "de",
            "en" or "eng" or "english" => "en",
            _ => "?"
        };
    }
}
