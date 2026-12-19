using System.Collections.Generic;
using NzbDrone.Core.Books;

namespace NzbDrone.Core.MetadataSource.BookInfo
{
    public class SeriesResource
    {
        public int ForeignId { get; set; }
        public string Title { get; set; }
        public string TitleSlug { get; set; }
        public string Description { get; set; }
        public int WorkCount { get; set; }
        public int PrimaryWorkCount { get; set; }
        public List<SeriesBook> SeriesBooks { get; set; } = new List<SeriesBook>();

        public List<SeriesWorkLinkResource> LinkItems { get; set; }
    }

    public class SeriesWorkLinkResource
    {
        public int ForeignWorkId { get; set; }
        public string PositionInSeries { get; set; }
        public int SeriesPosition { get; set; }
        public bool Primary { get; set; }
    }
}
