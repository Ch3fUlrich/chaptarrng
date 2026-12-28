using System.Collections.Generic;
using System.Linq;
using NzbDrone.Core.DecisionEngine.Specifications;
using NzbDrone.Core.Download;
using NzbDrone.Core.MediaFiles.BookImport;
using NzbDrone.Core.Parser.Model;

namespace NzbDrone.Core.MediaFiles
{
    public partial class DownloadedBooksImportService
    {
        internal static void ApplyTrackedReleaseEvidence(
            IEnumerable<ImportDecision<LocalBook>> decisions,
            RemoteBook remoteBook,
            DownloadClientItem downloadClientItem)
        {
            if (downloadClientItem == null || remoteBook == null)
            {
                return;
            }

            var parsed = remoteBook.ParsedBookInfo;
            var release = remoteBook.Release;
            var languages = ReleaseLanguageSpecification.GetDetectedReleaseLanguages(remoteBook);
            var sceneName = release?.Title;
            if (string.IsNullOrWhiteSpace(sceneName))
            {
                sceneName = downloadClientItem.Title;
            }

            if (string.IsNullOrWhiteSpace(sceneName))
            {
                sceneName = parsed?.ReleaseTitle;
            }

            var splitPart = NzbDrone.Core.Parser.ReleasePackDetector.ParseSplitPart(
                !string.IsNullOrWhiteSpace(release?.Title) ? release.Title : sceneName);

            sceneName = string.IsNullOrWhiteSpace(sceneName)
                ? null
                : NzbDrone.Core.Parser.Parser.RemoveFileExtension(sceneName);

            foreach (var decision in decisions ?? Enumerable.Empty<ImportDecision<LocalBook>>())
            {
                var localBook = decision?.Item;
                if (localBook == null)
                {
                    continue;
                }

                localBook.DownloadClientBookInfo = parsed;
                localBook.DetectedReleaseLanguages = languages;
                localBook.SceneSource = !string.IsNullOrWhiteSpace(sceneName);
                localBook.SceneName = sceneName ?? localBook.SceneName;
                if (!string.IsNullOrWhiteSpace(parsed?.ReleaseGroup))
                {
                    localBook.ReleaseGroup = parsed.ReleaseGroup;
                }

                localBook.IndexerFlags = release?.IndexerFlags ?? localBook.IndexerFlags;
                localBook.ReleasePart = splitPart?.Index ?? 0;
                localBook.ReleasePartCount = splitPart?.Count ?? 0;
                localBook.IsGraphicAudio = release?.IsGraphicAudio == true || parsed?.IsGraphicAudio == true;
                localBook.AudioProductionType = !string.IsNullOrWhiteSpace(parsed?.AudioProductionType)
                    ? parsed.AudioProductionType
                    : localBook.AudioProductionType;
                localBook.Narrator = !string.IsNullOrWhiteSpace(release?.Narrator)
                    ? release.Narrator
                    : !string.IsNullOrWhiteSpace(parsed?.Narrator) ? parsed.Narrator : localBook.Narrator;
            }
        }

    }
}
