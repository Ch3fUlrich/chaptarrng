using System;
using System.Globalization;
using System.Linq;
using System.Text.Json;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using Microsoft.AspNetCore.Http;

namespace Chaptarr.Http.Authentication
{
    /// <summary>
    /// Limits the optional SeerrNG service credential to book-library operations.
    /// </summary>
    public static class SeerrApiKeyAccessPolicy
    {
        private const string ApiPrefix = "/api/v1";
        private const long MaxCommandBodyBytes = 8192;
        private static readonly Regex ReadarrFacadePath = new Regex(
            @"^/readarr/(?:hc|gr)/(?:ebook|audiobook)/api/v1(?<suffix>/.*)?$",
            RegexOptions.IgnoreCase | RegexOptions.CultureInvariant | RegexOptions.Compiled);

        public static async Task<bool> IsAllowedAsync(HttpRequest request, bool allowQueueRemoval = false)
        {
            if (request == null)
            {
                return false;
            }

            var path = request.Path.Value?.TrimEnd('/');
            if (string.IsNullOrEmpty(path) ||
                path.Length > 2048)
            {
                return false;
            }

            if (string.Equals(request.Method, "GET", StringComparison.OrdinalIgnoreCase) &&
                (IsMediaCoverPath(path) || IsMediaCoverProxyPath(path)))
            {
                return true;
            }

            var suffix = GetApiSuffix(path);
            if (suffix == null)
            {
                return false;
            }

            var method = request.Method;
            if (string.Equals(method, "GET", StringComparison.OrdinalIgnoreCase))
            {
                return IsReadPathAllowed(suffix, request);
            }

            if (string.Equals(method, "POST", StringComparison.OrdinalIgnoreCase))
            {
                if (IsExactPath(suffix, "/book"))
                {
                    return true;
                }

                return IsExactPath(suffix, "/command") && await IsBookSearchCommandAsync(request);
            }

            if (string.Equals(method, "PUT", StringComparison.OrdinalIgnoreCase))
            {
                return IsNumericItemPath(suffix, "/book") ||
                       (IsExactPath(suffix, "/series/watch") && await IsSafeSeriesWatchRequestAsync(request)) ||
                       (IsSeriesNarratorPreferencePath(suffix) &&
                        await IsSafeSeriesNarratorPreferenceAsync(request));
            }

            if (string.Equals(method, "DELETE", StringComparison.OrdinalIgnoreCase))
            {
                return IsNumericItemPath(suffix, "/pendingauthorimport") ||
                       (allowQueueRemoval && IsNumericItemPath(suffix, "/queue") && IsQueueRemovalQueryAllowed(request));
            }

            return false;
        }

        private static bool IsQueueRemovalQueryAllowed(HttpRequest request)
        {
            // The controller defaults to removing client data. Require an explicit choice.
            if (!request.Query.ContainsKey("removeFromClient") || !HasValidOptionalMediaType(request))
            {
                return false;
            }

            foreach (var entry in request.Query)
            {
                if (string.Equals(entry.Key, "mediaType", StringComparison.OrdinalIgnoreCase))
                {
                    continue;
                }

                if (entry.Value.Count != 1 || !bool.TryParse(entry.Value[0], out var enabled))
                {
                    return false;
                }

                switch (entry.Key.ToLowerInvariant())
                {
                    case "removefromclient":
                    case "blocklist":
                    case "skipredownload":
                    case "changecategory" when !enabled:
                        break;
                    default:
                        return false;
                }
            }

            return true;
        }

        private static string GetApiSuffix(string path)
        {
            if (path.StartsWith(ApiPrefix, StringComparison.OrdinalIgnoreCase))
            {
                var suffix = path.Substring(ApiPrefix.Length);
                return suffix.Length == 0 || suffix[0] == '/' ? suffix : null;
            }

            var facade = ReadarrFacadePath.Match(path);
            return facade.Success ? facade.Groups["suffix"].Value : null;
        }

        private static bool IsReadPathAllowed(string path, HttpRequest request)
        {
            if (IsExactPath(path, "/history") || IsExactPath(path, "/bookfile"))
            {
                // Conflicting selectors must not override the book filter in the controller.
                return HasSinglePositiveIdQuery(request, "bookId") &&
                       !request.Query.ContainsKey("unmapped") &&
                       !request.Query.ContainsKey("authorId") &&
                       !request.Query.ContainsKey("bookFileIds");
            }

            if (IsExactPath(path, "/bookshelf/legacy-identities"))
            {
                return IsLegacyIdentityMapQueryAllowed(request);
            }

            switch (path.ToLowerInvariant())
            {
                case "/system/status":
                case "/system/capabilities":
                case "/rootfolder":
                case "/qualityprofile":
                case "/metadataprofile":
                case "/tag":
                case "/book":
                case "/book/paged":
                case "/book/lookup":
                    return true;
                case "/series/watch/capabilities":
                    // The SeerrNG API client appends its selected mediaType to
                    // every request. Accept that single bounded selector while
                    // keeping unrelated query parameters out of this contract.
                    return request.Query.Keys.All(key =>
                               string.Equals(key, "mediaType", StringComparison.OrdinalIgnoreCase)) &&
                           HasValidOptionalMediaType(request);
                case "/series/watch":
                    return IsSeriesWatchQueryAllowed(request);
                case "/library/search":
                    return IsLibrarySearchQueryAllowed(request);
                case "/series/narrators/matrix":
                    return IsSeriesNarratorMatrixQueryAllowed(request);
                case "/author":
                case "/author/lookup":
                case "/edition":
                case "/queue":
                case "/pendingauthorimport":
                    return true;
            }

            return IsNumericItemPath(path, "/book") ||
                   IsBookEditionCatalogPath(path) ||
                   IsNumericItemPath(path, "/author") ||
                   IsNumericItemPath(path, "/pendingauthorimport") ||
                   IsNumericItemPath(path, "/command") ||
                   IsMediaCoverPath(path);
        }

        private static bool IsLibrarySearchQueryAllowed(HttpRequest request)
        {
            if (request.Query.Keys.Any(key =>
                    !string.Equals(key, "term", StringComparison.OrdinalIgnoreCase) &&
                    !string.Equals(key, "limit", StringComparison.OrdinalIgnoreCase) &&
                    !string.Equals(key, "mediaType", StringComparison.OrdinalIgnoreCase)))
            {
                return false;
            }

            var terms = request.Query["term"];
            if (terms.Count != 1 || string.IsNullOrWhiteSpace(terms[0]) || terms[0].Length > 256)
            {
                return false;
            }

            var limits = request.Query["limit"];
            if (limits.Count > 1 ||
                (limits.Count == 1 &&
                 (!int.TryParse(limits[0], NumberStyles.None, CultureInfo.InvariantCulture, out var limit) ||
                  limit is < 1 or > 50)))
            {
                return false;
            }

            return HasValidOptionalMediaType(request);
        }

        private static bool HasValidOptionalMediaType(HttpRequest request)
        {
            var mediaTypes = request.Query["mediaType"];
            return mediaTypes.Count <= 1 &&
                   (mediaTypes.Count == 0 ||
                    string.Equals(mediaTypes[0], "ebook", StringComparison.OrdinalIgnoreCase) ||
                    string.Equals(mediaTypes[0], "audiobook", StringComparison.OrdinalIgnoreCase));
        }

        private static bool IsLegacyIdentityMapQueryAllowed(HttpRequest request)
        {
            if (request.Query.Keys.Any(key =>
                    !string.Equals(key, "entityType", StringComparison.OrdinalIgnoreCase) &&
                    !string.Equals(key, "sourceIds", StringComparison.OrdinalIgnoreCase)))
            {
                return false;
            }

            var entityTypes = request.Query["entityType"];
            var entityType = entityTypes.Count == 1 ? entityTypes[0] : null;
            if (entityType == null ||
                !(string.Equals(entityType, "Author", StringComparison.OrdinalIgnoreCase) ||
                  string.Equals(entityType, "Book", StringComparison.OrdinalIgnoreCase) ||
                  string.Equals(entityType, "Edition", StringComparison.OrdinalIgnoreCase) ||
                  string.Equals(entityType, "BookFile", StringComparison.OrdinalIgnoreCase)))
            {
                return false;
            }

            var sourceIds = request.Query["sourceIds"];
            if (sourceIds.Count is < 1 or > 500)
            {
                return false;
            }

            return sourceIds.All(sourceId =>
                int.TryParse(sourceId, NumberStyles.None, CultureInfo.InvariantCulture, out var parsedId) &&
                parsedId > 0);
        }

        private static bool IsBookEditionCatalogPath(string path)
        {
            const string prefix = "/book/";
            const string suffix = "/editions/catalog";
            if (!path.StartsWith(prefix, StringComparison.OrdinalIgnoreCase) ||
                !path.EndsWith(suffix, StringComparison.OrdinalIgnoreCase))
            {
                return false;
            }

            var id = path.Substring(prefix.Length, path.Length - prefix.Length - suffix.Length);
            return int.TryParse(id, NumberStyles.None, CultureInfo.InvariantCulture, out var parsedId) &&
                   parsedId > 0;
        }

        private static bool IsSeriesNarratorPreferencePath(string path)
        {
            const string prefix = "/series/";
            const string suffix = "/narrators/preferred";
            if (!path.StartsWith(prefix, StringComparison.OrdinalIgnoreCase) ||
                !path.EndsWith(suffix, StringComparison.OrdinalIgnoreCase))
            {
                return false;
            }

            var id = path.Substring(prefix.Length, path.Length - prefix.Length - suffix.Length);
            return int.TryParse(id, NumberStyles.None, CultureInfo.InvariantCulture, out var parsedId) &&
                   parsedId > 0;
        }

        private static bool IsSeriesNarratorMatrixQueryAllowed(HttpRequest request)
        {
            var title = request.Query["title"];
            var authorId = request.Query["authorId"];
            if (request.Query.Keys.Any(key =>
                    !string.Equals(key, "title", StringComparison.OrdinalIgnoreCase) &&
                    !string.Equals(key, "authorId", StringComparison.OrdinalIgnoreCase) &&
                    !string.Equals(key, "mediaType", StringComparison.OrdinalIgnoreCase)) ||
                title.Count != 1 ||
                string.IsNullOrWhiteSpace(title[0]) ||
                title[0].Length > 256 ||
                authorId.Count > 1 ||
                !HasAudiobookMediaType(request))
            {
                return false;
            }

            return authorId.Count == 0 ||
                   (int.TryParse(authorId[0], NumberStyles.None, CultureInfo.InvariantCulture, out var parsedAuthorId) &&
                    parsedAuthorId > 0);
        }

        private static bool HasAudiobookMediaType(HttpRequest request)
        {
            var mediaType = request.Query["mediaType"];
            return mediaType.Count == 1 &&
                   string.Equals(mediaType[0], "audiobook", StringComparison.OrdinalIgnoreCase);
        }

        private static bool HasOnlyAudiobookMediaType(HttpRequest request)
        {
            return request.Query.Keys.All(key =>
                       string.Equals(key, "mediaType", StringComparison.OrdinalIgnoreCase)) &&
                   HasAudiobookMediaType(request);
        }

        private static async Task<bool> IsSafeSeriesNarratorPreferenceAsync(HttpRequest request)
        {
            if (!HasOnlyAudiobookMediaType(request))
            {
                return false;
            }

            if (request.ContentLength == null ||
                request.ContentLength <= 0 ||
                request.ContentLength > MaxCommandBodyBytes ||
                request.ContentType == null ||
                !request.ContentType.StartsWith("application/json", StringComparison.OrdinalIgnoreCase))
            {
                return false;
            }

            request.EnableBuffering();
            try
            {
                using (var document = await JsonDocument.ParseAsync(
                    request.Body,
                    new JsonDocumentOptions { MaxDepth = 8 },
                    request.HttpContext.RequestAborted))
                {
                    var root = document.RootElement;
                    var narratorValue = root.ValueKind == JsonValueKind.Object &&
                                        TryGetUniquePropertyIgnoreCase(root, "narrator", out var narratorProperty) &&
                                        narratorProperty.ValueKind == JsonValueKind.String
                        ? narratorProperty.GetString()
                        : null;
                    if (root.ValueKind != JsonValueKind.Object ||
                        root.EnumerateObject().Count() != 3 ||
                        root.EnumerateObject().Any(property =>
                            !string.Equals(property.Name, "narrator", StringComparison.OrdinalIgnoreCase) &&
                            !string.Equals(property.Name, "applyToAllBooks", StringComparison.OrdinalIgnoreCase) &&
                            !string.Equals(property.Name, "overrideExisting", StringComparison.OrdinalIgnoreCase)) ||
                        narratorValue == null ||
                        string.IsNullOrWhiteSpace(narratorValue) ||
                        narratorValue.Length > 256 ||
                        !TryGetUniquePropertyIgnoreCase(root, "applyToAllBooks", out var applyToAllBooks) ||
                        applyToAllBooks.ValueKind != JsonValueKind.True ||
                        !TryGetUniquePropertyIgnoreCase(root, "overrideExisting", out var overrideExisting) ||
                        overrideExisting.ValueKind != JsonValueKind.False)
                    {
                        return false;
                    }

                    return true;
                }
            }
            catch (JsonException)
            {
                return false;
            }
            finally
            {
                if (request.Body.CanSeek)
                {
                    request.Body.Position = 0;
                }
            }
        }

        private static bool IsSeriesWatchQueryAllowed(HttpRequest request)
        {
            if (request.Query.Keys.Count != 2 ||
                request.Query.Keys.Any(key =>
                    !string.Equals(key, "providerId", StringComparison.OrdinalIgnoreCase) &&
                    !string.Equals(key, "mediaType", StringComparison.OrdinalIgnoreCase)))
            {
                return false;
            }

            var providerIds = request.Query["providerId"];
            var mediaTypes = request.Query["mediaType"];
            return providerIds.Count == 1 &&
                   IsSeriesWatchProviderId(providerIds[0]) &&
                   mediaTypes.Count == 1 &&
                   IsSeriesWatchMediaType(mediaTypes[0]);
        }

        private static async Task<bool> IsSafeSeriesWatchRequestAsync(HttpRequest request)
        {
            if (request.ContentLength == null ||
                request.ContentLength <= 0 ||
                request.ContentLength > MaxCommandBodyBytes ||
                request.ContentType == null ||
                !request.ContentType.StartsWith("application/json", StringComparison.OrdinalIgnoreCase))
            {
                return false;
            }

            request.EnableBuffering();
            try
            {
                using (var document = await JsonDocument.ParseAsync(
                    request.Body,
                    new JsonDocumentOptions { MaxDepth = 8 },
                    request.HttpContext.RequestAborted))
                {
                    var root = document.RootElement;
                    if (root.ValueKind != JsonValueKind.Object ||
                        root.EnumerateObject().Count() != 8 ||
                        root.EnumerateObject().Any(property =>
                            !string.Equals(property.Name, "enabled", StringComparison.OrdinalIgnoreCase) &&
                            !string.Equals(property.Name, "includeExtras", StringComparison.OrdinalIgnoreCase) &&
                            !string.Equals(property.Name, "rootFolder", StringComparison.OrdinalIgnoreCase) &&
                            !string.Equals(property.Name, "qualityProfileId", StringComparison.OrdinalIgnoreCase) &&
                            !string.Equals(property.Name, "metadataProfileId", StringComparison.OrdinalIgnoreCase) &&
                            !string.Equals(property.Name, "searchForMissing", StringComparison.OrdinalIgnoreCase) &&
                            !string.Equals(property.Name, "providerId", StringComparison.OrdinalIgnoreCase) &&
                            !string.Equals(property.Name, "mediaType", StringComparison.OrdinalIgnoreCase)) ||
                        !TryGetUniquePropertyIgnoreCase(root, "enabled", out var enabled) ||
                        (enabled.ValueKind != JsonValueKind.True && enabled.ValueKind != JsonValueKind.False) ||
                        !TryGetUniquePropertyIgnoreCase(root, "includeExtras", out var includeExtras) ||
                        (includeExtras.ValueKind != JsonValueKind.True && includeExtras.ValueKind != JsonValueKind.False) ||
                        !TryGetUniquePropertyIgnoreCase(root, "searchForMissing", out var searchForMissing) ||
                        (searchForMissing.ValueKind != JsonValueKind.True && searchForMissing.ValueKind != JsonValueKind.False) ||
                        !TryGetUniquePropertyIgnoreCase(root, "rootFolder", out var rootFolder) ||
                        rootFolder.ValueKind != JsonValueKind.String ||
                        (enabled.GetBoolean() && (string.IsNullOrWhiteSpace(rootFolder.GetString()) || rootFolder.GetString().Length > 1024)) ||
                        !TryGetUniquePropertyIgnoreCase(root, "qualityProfileId", out var qualityProfileId) ||
                        qualityProfileId.ValueKind != JsonValueKind.Number ||
                        !qualityProfileId.TryGetInt32(out var parsedQualityProfileId) ||
                        parsedQualityProfileId < (enabled.GetBoolean() ? 1 : 0) ||
                        !TryGetUniquePropertyIgnoreCase(root, "metadataProfileId", out var metadataProfileId) ||
                        metadataProfileId.ValueKind != JsonValueKind.Number ||
                        !metadataProfileId.TryGetInt32(out var parsedMetadataProfileId) ||
                        parsedMetadataProfileId < (enabled.GetBoolean() ? 1 : 0) ||
                        !TryGetUniquePropertyIgnoreCase(root, "providerId", out var providerId) ||
                        providerId.ValueKind != JsonValueKind.String ||
                        !IsSeriesWatchProviderId(providerId.GetString()) ||
                        !TryGetUniquePropertyIgnoreCase(root, "mediaType", out var mediaType) ||
                        mediaType.ValueKind != JsonValueKind.String ||
                        !IsSeriesWatchMediaType(mediaType.GetString()) ||
                        !HasOnlyOptionalMediaType(request, mediaType.GetString()))
                    {
                        return false;
                    }

                    return true;
                }
            }
            catch (JsonException)
            {
                return false;
            }
            finally
            {
                if (request.Body.CanSeek)
                {
                    request.Body.Position = 0;
                }
            }
        }

        private static bool IsSeriesWatchProviderId(string value)
        {
            if (string.IsNullOrWhiteSpace(value))
            {
                return false;
            }

            var parts = value.Trim().Split(':');
            return parts.Length == 2 &&
                   (string.Equals(parts[0], "hc", StringComparison.OrdinalIgnoreCase) ||
                    string.Equals(parts[0], "gr", StringComparison.OrdinalIgnoreCase)) &&
                   int.TryParse(parts[1], NumberStyles.None, CultureInfo.InvariantCulture, out var id) &&
                   id > 0;
        }

        private static bool IsSeriesWatchMediaType(string value)
        {
            return string.Equals(value, "ebook", StringComparison.OrdinalIgnoreCase) ||
                   string.Equals(value, "audiobook", StringComparison.OrdinalIgnoreCase);
        }

        private static bool HasOnlyOptionalMediaType(HttpRequest request, string expectedMediaType)
        {
            if (request.Query.Keys.Any(key =>
                    !string.Equals(key, "mediaType", StringComparison.OrdinalIgnoreCase)))
            {
                return false;
            }

            var mediaTypes = request.Query["mediaType"];
            return mediaTypes.Count == 0 ||
                   (mediaTypes.Count == 1 &&
                    IsSeriesWatchMediaType(mediaTypes[0]) &&
                    string.Equals(mediaTypes[0], expectedMediaType, StringComparison.OrdinalIgnoreCase));
        }

        private static bool HasSinglePositiveIdQuery(HttpRequest request, string name)
        {
            var values = request.Query[name];
            return values.Count == 1 &&
                   int.TryParse(values[0], NumberStyles.None, CultureInfo.InvariantCulture, out var id) &&
                   id > 0;
        }

        private static bool IsExactPath(string actual, string expected)
        {
            return string.Equals(actual, expected, StringComparison.OrdinalIgnoreCase);
        }

        private static bool IsNumericItemPath(string path, string prefix)
        {
            if (!path.StartsWith(prefix + "/", StringComparison.OrdinalIgnoreCase))
            {
                return false;
            }

            var id = path.Substring(prefix.Length + 1);
            return id.Length > 0 &&
                   int.TryParse(id, NumberStyles.None, CultureInfo.InvariantCulture, out var parsedId) &&
                   parsedId > 0;
        }

        private static bool IsMediaCoverPath(string path)
        {
            var segments = path.Split('/');
            if (segments.Length == 4 &&
                string.Equals(segments[1], "MediaCover", StringComparison.OrdinalIgnoreCase) &&
                int.TryParse(segments[2], NumberStyles.None, CultureInfo.InvariantCulture, out var bookId) &&
                bookId > 0)
            {
                return IsSafeImageName(segments[3]);
            }

            return segments.Length == 5 &&
                   string.Equals(segments[1], "MediaCover", StringComparison.OrdinalIgnoreCase) &&
                   (string.Equals(segments[2], "author", StringComparison.OrdinalIgnoreCase) ||
                    string.Equals(segments[2], "book", StringComparison.OrdinalIgnoreCase) ||
                    string.Equals(segments[2], "Books", StringComparison.OrdinalIgnoreCase)) &&
                   int.TryParse(segments[3], NumberStyles.None, CultureInfo.InvariantCulture, out var authorId) &&
                   authorId > 0 &&
                   IsSafeImageName(segments[4]);
        }

        internal static bool IsMediaCoverProxyPath(string path)
        {
            var segments = path?.Split('/');
            return segments?.Length == 4 &&
                   string.Equals(segments[1], "MediaCoverProxy", StringComparison.OrdinalIgnoreCase) &&
                   segments[2].Length == 64 && segments[2].All(Uri.IsHexDigit) &&
                   IsSafeImageName(segments[3]);
        }

        private static bool IsSafeImageName(string filename)
        {
            if (string.IsNullOrWhiteSpace(filename) || filename.Contains("..") || filename.Contains('\\'))
            {
                return false;
            }

            var extension = System.IO.Path.GetExtension(filename);
            return extension.Equals(".jpg", StringComparison.OrdinalIgnoreCase) ||
                   extension.Equals(".jpeg", StringComparison.OrdinalIgnoreCase) ||
                   extension.Equals(".png", StringComparison.OrdinalIgnoreCase) ||
                   extension.Equals(".webp", StringComparison.OrdinalIgnoreCase);
        }

        private static async Task<bool> IsBookSearchCommandAsync(HttpRequest request)
        {
            if (request.ContentLength == null ||
                request.ContentLength <= 0 ||
                request.ContentLength > MaxCommandBodyBytes ||
                request.ContentType == null ||
                !request.ContentType.StartsWith("application/json", StringComparison.OrdinalIgnoreCase))
            {
                return false;
            }

            request.EnableBuffering();
            try
            {
                using (var document = await JsonDocument.ParseAsync(
                    request.Body,
                    new JsonDocumentOptions { MaxDepth = 8 },
                    request.HttpContext.RequestAborted))
                {
                    var root = document.RootElement;
                    if (root.ValueKind != JsonValueKind.Object ||
                        !TryGetUniquePropertyIgnoreCase(root, "name", out var name) ||
                        name.ValueKind != JsonValueKind.String ||
                        !string.Equals(name.GetString(), "BookSearch", StringComparison.OrdinalIgnoreCase) ||
                        !TryGetUniquePropertyIgnoreCase(root, "bookIds", out var bookIds) ||
                        bookIds.ValueKind != JsonValueKind.Array ||
                        bookIds.GetArrayLength() != 1)
                    {
                        return false;
                    }

                    var bookId = bookIds[0];
                    return bookId.ValueKind == JsonValueKind.Number &&
                           bookId.TryGetInt32(out var parsedId) &&
                           parsedId > 0;
                }
            }
            catch (JsonException)
            {
                return false;
            }
            finally
            {
                if (request.Body.CanSeek)
                {
                    request.Body.Position = 0;
                }
            }
        }

        private static bool TryGetUniquePropertyIgnoreCase(
            JsonElement element,
            string propertyName,
            out JsonElement value)
        {
            var found = false;
            value = default;
            foreach (var property in element.EnumerateObject())
            {
                if (string.Equals(property.Name, propertyName, StringComparison.OrdinalIgnoreCase))
                {
                    if (found)
                    {
                        value = default;
                        return false;
                    }

                    value = property.Value;
                    found = true;
                }
            }

            if (!found)
            {
                value = default;
            }

            return found;
        }
    }
}
