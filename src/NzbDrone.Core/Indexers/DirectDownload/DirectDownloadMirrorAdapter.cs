using System;
using System.Collections.Generic;
using System.Globalization;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using System.Web;
using NzbDrone.Core.Parser.Model;

namespace NzbDrone.Core.Indexers.DirectDownload
{
    public sealed class DirectDownloadMirrorAdapter
    {
        private static readonly Regex RowRegex = new Regex(@"<tr\b[^>]*>(?<row>.*?)</tr>",
            RegexOptions.IgnoreCase | RegexOptions.Compiled | RegexOptions.Singleline);
        private static readonly Regex CellRegex = new Regex(@"<td\b[^>]*>(?<cell>.*?)</td>",
            RegexOptions.IgnoreCase | RegexOptions.Compiled | RegexOptions.Singleline);
        private static readonly Regex LinkRegex = new Regex(@"<a\b[^>]*>(?<content>.*?)</a>",
            RegexOptions.IgnoreCase | RegexOptions.Compiled | RegexOptions.Singleline);
        private static readonly Regex AttributeHrefRegex = new Regex(@"href\s*=\s*(?:""(?<href>[^""]*)""|'(?<href>[^']*)'|(?<href>[^\s>]+))",
            RegexOptions.IgnoreCase | RegexOptions.Compiled | RegexOptions.Singleline);
        private static readonly Regex GetLinkRegex = new Regex(@">GET</a>", RegexOptions.IgnoreCase | RegexOptions.Compiled);
        private static readonly Regex HrefRegex = new Regex(@"href=""(?<href>[^""]+)""", RegexOptions.IgnoreCase | RegexOptions.Compiled);
        private static readonly Regex SizeRegex = new Regex(@"(?<value>\d+(?:\.\d+)?)\s*(?<unit>KB|MB|GB|TB)", RegexOptions.IgnoreCase | RegexOptions.Compiled);

        private readonly DirectDownloadResponseReader _reader;

        public DirectDownloadMirrorAdapter(DirectDownloadResponseReader reader)
        {
            _reader = reader;
        }

        internal async Task<DirectDownloadAdapterResult> SearchAsync(Uri baseUri, DirectDownloadProbeRequest request, DirectDownloadSearchUrlTemplate searchUrlTemplate = null)
        {
            var supported = false;
            foreach (var searchTerm in DirectDownloadSearchTerms.Build(request))
            {
                var searchUri = searchUrlTemplate == null
                    ? new Uri(baseUri, $"index.php?req={HttpUtility.UrlEncode(searchTerm)}&columns[]=t&objects[]=f&topics[]=l")
                    : searchUrlTemplate.BuildUri(baseUri, searchTerm, request.RequestTimeout);
                var response = await _reader.GetAsync(searchUri, request);
                if (response.Content.IndexOf("<table", StringComparison.OrdinalIgnoreCase) < 0)
                {
                    continue;
                }

                supported = true;
                var releases = new List<ReleaseInfo>();
                var candidateCount = 0;
                foreach (Match rowMatch in RowRegex.Matches(response.Content))
                {
                    if (candidateCount >= DirectDownloadSearchTerms.MaxSearchCandidates)
                    {
                        break;
                    }

                    var cells = CellRegex.Matches(rowMatch.Groups["row"].Value);
                    if (cells.Count < 9)
                    {
                        continue;
                    }

                    var infoLink = LinkRegex.Match(cells[0].Groups["cell"].Value);
                    var mirrorLink = LinkRegex.Match(cells[8].Groups["cell"].Value);
                    if (!infoLink.Success || !mirrorLink.Success)
                    {
                        continue;
                    }

                    var infoMatch = AttributeHrefRegex.Match(infoLink.Value);
                    var mirrorMatch = AttributeHrefRegex.Match(mirrorLink.Value);
                    if (!infoMatch.Success || !mirrorMatch.Success)
                    {
                        continue;
                    }

                    var title = GetText(infoLink.Groups["content"].Value);
                    var sourceAuthor = GetText(cells[1].Groups["cell"].Value);
                    var extension = GetText(cells[7].Groups["cell"].Value).ToLowerInvariant();
                    if (!DirectDownloadReleaseFactory.AllowedExtensions.Contains(extension))
                    {
                        continue;
                    }

                    candidateCount++;
                    var mirrorHref = HttpUtility.HtmlDecode(mirrorMatch.Groups["href"].Value).Trim();
                    var infoHref = HttpUtility.HtmlDecode(infoMatch.Groups["href"].Value).Trim();
                    if (!Uri.TryCreate(baseUri, mirrorHref, out var mirrorUri) ||
                        !Uri.TryCreate(baseUri, infoHref, out var infoUri) ||
                        (mirrorUri.Scheme != Uri.UriSchemeHttp && mirrorUri.Scheme != Uri.UriSchemeHttps) ||
                        (infoUri.Scheme != Uri.UriSchemeHttp && infoUri.Scheme != Uri.UriSchemeHttps))
                    {
                        continue;
                    }

                    releases.Add(DirectDownloadReleaseFactory.Create(
                        sourceAuthor,
                        title,
                        extension,
                        ParseSizeBytes(GetText(cells[6].Groups["cell"].Value)),
                        ResolvePublishDate(GetText(cells[3].Groups["cell"].Value)),
                        request.Isbn,
                        infoUri.AbsoluteUri,
                        mirrorUri.AbsoluteUri,
                        DirectDownloadSourceFamily.MirrorIndex));
                }

                if (releases.Count > 0)
                {
                    return new DirectDownloadAdapterResult(true, releases);
                }
            }

            return new DirectDownloadAdapterResult(supported, Array.Empty<ReleaseInfo>());
        }

        private async Task<string> ResolveDownloadUrlAsync(Uri mirrorUri, DirectDownloadProbeRequest request)
        {
            var response = await _reader.GetAsync(mirrorUri, request);
            if (GetLinkRegex.IsMatch(response.Content))
            {
                var match = HrefRegex.Match(response.Content);
                if (match.Success)
                {
                    var resolved = new Uri(mirrorUri, match.Groups["href"].Value).AbsoluteUri;
                    return DirectDownloadUrlSafety.ValidateAbsoluteHttpOrHttpsUri(new Uri(resolved), resolved, request.RequestTimeout).AbsoluteUri;
                }
            }

            return null;
        }

        private static string GetText(string html)
        {
            return HttpUtility.HtmlDecode(Regex.Replace(html ?? string.Empty, @"<[^>]+>", " ")).Trim();
        }

        private static long ParseSizeBytes(string sizeText)
        {
            var match = SizeRegex.Match(sizeText ?? string.Empty);
            if (!match.Success)
            {
                return 0;
            }

            var value = double.Parse(match.Groups["value"].Value, CultureInfo.InvariantCulture);
            var factor = match.Groups["unit"].Value.ToUpperInvariant() switch
            {
                "KB" => 1024L,
                "MB" => 1024L * 1024L,
                "GB" => 1024L * 1024L * 1024L,
                "TB" => 1024L * 1024L * 1024L * 1024L,
                _ => 1L
            };

            return (long)(value * factor);
        }

        private static DateTime ResolvePublishDate(string yearText)
        {
            return int.TryParse(yearText, out var year)
                ? new DateTime(year, 1, 1, 0, 0, 0, DateTimeKind.Utc)
                : DateTime.UtcNow;
        }
    }
}
