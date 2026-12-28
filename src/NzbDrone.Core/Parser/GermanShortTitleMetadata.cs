namespace NzbDrone.Core.Parser
{
    internal static class GermanShortTitleMetadata
    {
        // Short-title matching works on normalized tokens with diacritics removed.
        public static bool Contains(string token) => token is
            "german" or "deutsch" or "horbuch" or "hoerbuch" or "ungekurzt" or "ungekuerzt" or
            "gekurzt" or "gekuerzt" or "horspiel" or "hoerspiel" or "folge" or "band" or "teil";
    }
}
