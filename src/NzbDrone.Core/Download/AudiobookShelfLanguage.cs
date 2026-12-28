using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.RegularExpressions;
using NzbDrone.Core.Books;
using NzbDrone.Core.Parser;
using NzbDrone.Core.Parser.Model;

namespace NzbDrone.Core.Download
{
    internal static class AudiobookShelfLanguage
    {
        private static readonly HashSet<string> LanguageTagNames = new(StringComparer.OrdinalIgnoreCase)
        {
            "LANGUAGE", "LANG", "TLAN", "©lan", "----:com.apple.iTunes:LANGUAGE"
        };

        private static readonly Regex RegionSuffix = new(@"(?:\s*\(\s*[a-zA-Z]{2}\s*\)|\s*/\s*[A-Z]{2}|[-_][A-Z]{2,4})$", RegexOptions.None);
        private static readonly Regex ChapterNumberPrefix = new(@"^\s*\d{1,3}\s*[-.]", RegexOptions.NonBacktracking);
        private static readonly Regex BracketedLanguage = new(@"\[([^\[\]]+)\]|\(([^()]*)\)", RegexOptions.NonBacktracking);
        private static readonly Regex ReleaseLanguageSuffix = new(@"(?:[. _-])([\p{L}]{4,})(?:[. _-]+(?:m4b|mp3|flac|aac|audiobook|h[öo]rbuch|unabridged))*$",
            RegexOptions.IgnoreCase | RegexOptions.NonBacktracking);

        public static (string Language, string Source) Decide(Book book, Edition edition, IReadOnlyCollection<string> detected)
        {
            var wanted = book.IsWantedVariantRow() ? Normalize(book.LanguageCode) : null;
            var editionLanguage = Normalize(edition?.Language);
            var languages = (detected ?? Array.Empty<string>()).Select(Normalize).OfType<string>().Distinct().Take(2).ToList();
            if (languages.Count > 1)
            {
                return ("?", "language conflict");
            }

            if (languages.Count == 1)
            {
                var language = languages[0];
                if ((editionLanguage != null && editionLanguage != language) || (wanted != null && wanted != language))
                {
                    return ("?", "language conflict");
                }

                return (ShelfLanguage(language), "release");
            }

            if (wanted != null)
            {
                return (ShelfLanguage(wanted), "wanted-version");
            }

            if (editionLanguage != null)
            {
                return (ShelfLanguage(editionLanguage), "edition");
            }

            var metadata = Normalize(book.LanguageCode) ?? Normalize(book.LanguageName);
            return (ShelfLanguage(metadata), metadata == null ? "unknown" : "metadata");
        }

        public static IReadOnlyCollection<string> ForImport(IEnumerable<LocalBook> files, Book book, Author author)
        {
            var parts = files.ToList();
            var explicitLanguages = parts.SelectMany(file =>
                (file.DetectedReleaseLanguages ?? Array.Empty<string>()).Concat(EmbeddedLanguages(file)))
                .Select(Normalize).OfType<string>().ToHashSet();
            if (explicitLanguages.Count > 0)
            {
                return explicitLanguages;
            }

            return parts.SelectMany(file => new[]
                {
                    (file.DownloadClientBookInfo?.ReleaseTitle ?? file.SceneName, file.DownloadClientBookInfo),
                    (file.FolderTrackInfo?.ReleaseTitle, file.FolderTrackInfo),
                    (Path.GetFileNameWithoutExtension(file.Path), (ParsedBookInfo)null)
                }.SelectMany(source => ReleaseNameLanguages(source.Item1, source.Item2, file, book, author)))
                .ToHashSet();
        }

        private static IEnumerable<string> EmbeddedLanguages(LocalBook file) =>
            (file.RawTags?.AllTags ?? new Dictionary<string, List<string>>())
                .Where(tag => LanguageTagNames.Contains(tag.Key) && tag.Value != null)
                .SelectMany(tag => tag.Value)
                .OfType<string>()
                .SelectMany(value => value.Split(new[] { ',', ';', '\0' }, StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries))
                .SelectMany(value => StripRegion(value).Split('/', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries));

        private static IEnumerable<string> ReleaseNameLanguages(string name, ParsedBookInfo parsed, LocalBook file, Book book, Author author)
        {
            if (string.IsNullOrWhiteSpace(name))
            {
                yield break;
            }

            var title = parsed?.BookTitle ?? book.Title;
            var releaseTitle = !ChapterNumberPrefix.IsMatch(name) && ContainsPhrase(name, title);
            foreach (var phrase in new[]
            {
                title, book.Title, book.OriginalTitle, book.Subtitle, book.SeriesName, parsed?.SeriesTitle,
                file.Edition?.Title, file.Edition?.Subtitle, author?.Name, parsed?.AuthorName,
                file.Narrator, parsed?.Narrator, file.ReleaseGroup, parsed?.ReleaseGroup
            }.Where(value => !string.IsNullOrWhiteSpace(value)).OrderByDescending(value => value.Length))
            {
                name = Regex.Replace(name, PhrasePattern(phrase), " ", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);
            }

            foreach (Match match in BracketedLanguage.Matches(name))
            {
                var language = Normalize(match.Groups[1].Success ? match.Groups[1].Value : match.Groups[2].Value);
                if (language != null)
                {
                    yield return language;
                }
            }

            // A bare word is only a language suffix on a recognizable release title.
            // Short language codes require brackets so chapter words like "it" and "es" are never inferred.
            if (releaseTitle && Normalize(ReleaseLanguageSuffix.Match(name).Groups[1].Value) is { } suffixLanguage)
            {
                yield return suffixLanguage;
            }
        }

        private static bool ContainsPhrase(string name, string phrase) =>
            !string.IsNullOrWhiteSpace(phrase) && Regex.IsMatch(name, PhrasePattern(phrase), RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);

        private static string PhrasePattern(string phrase) =>
            @"(?<![\p{L}\p{N}])" + string.Join(@"[. _-]+", phrase.Split(new[] { ' ', '.', '_', '-' }, StringSplitOptions.RemoveEmptyEntries).Select(Regex.Escape)) +
            @"(?![\p{L}\p{N}])";

        private static string StripRegion(string value) => RegionSuffix.Replace(value.Trim(), string.Empty).Trim();

        private static string Normalize(string language)
        {
            var code = language == null ? null : StripRegion(language).ToLowerInvariant();
            return code switch
            {
                null or "" or "und" or "unknown" or "mul" or "zxx" => null,
                "deutsch" or "ger" => "de",
                "français" or "francais" or "fre" => "fr",
                "español" or "espanol" => "es",
                "ita" or "italiano" => "it",
                _ => (IsoLanguages.Find(code.Split('-', '_')[0]) ?? IsoLanguages.FindByName(code))?.TwoLetterCode
            };
        }

        private static string ShelfLanguage(string language) => language is "en" or "de" ? language : "?";
    }
}
