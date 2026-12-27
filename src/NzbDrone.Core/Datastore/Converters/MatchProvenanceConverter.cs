using System.Text.Json;
using NLog;
using NzbDrone.Core.MediaFiles;

namespace NzbDrone.Core.Datastore.Converters
{
    public sealed class MatchProvenanceConverter : EmbeddedDocumentConverter<MatchProvenance>
    {
        private static readonly Logger Logger = LogManager.GetCurrentClassLogger();

        public override MatchProvenance Parse(object value)
        {
            try
            {
                return base.Parse(value);
            }
            catch (JsonException)
            {
                // Null leaves MatchProvenanceLoaded false so unrelated updates preserve the stored text.
                Logger.Warn("Unreadable book file match provenance; treating it as unknown.");
                return null;
            }
        }
    }
}
