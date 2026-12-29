using NzbDrone.Common.Messaging;

namespace NzbDrone.Core.MediaFiles.Events
{
    public class BookFileDeletedEvent : IEvent
    {
        public BookFile BookFile { get; private set; }
        public DeleteMediaFileReason Reason { get; private set; }
        internal bool ReplicasManagedByUpgrade { get; init; }

        public BookFileDeletedEvent(BookFile bookFile, DeleteMediaFileReason reason)
        {
            BookFile = bookFile;
            Reason = reason;
        }
    }
}
