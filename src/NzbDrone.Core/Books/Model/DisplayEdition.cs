namespace NzbDrone.Core.Books
{
    // Materialized by queries that omit Edition columns. BasicRepository rejects writes of this type.
    internal sealed class DisplayEdition : Edition
    {
    }
}
