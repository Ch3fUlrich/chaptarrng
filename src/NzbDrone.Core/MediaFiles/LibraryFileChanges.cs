using System;
using NzbDrone.Core.Books.Commands;
using NzbDrone.Core.MediaFiles.Commands;
using NzbDrone.Core.Configuration;

namespace NzbDrone.Core.MediaFiles
{
    public static class LibraryFileChanges
    {
        public const string DisabledMessage = "Replacing and moving library files is disabled. Enable Allow replacing and moving library files to perform this operation.";

        public static bool RefusesCommand(Type type, IConfigService config) =>
            (type == typeof(MoveAuthorCommand) || type == typeof(BulkMoveAuthorCommand) ||
            type == typeof(MoveAuthorMediaCommand) || type == typeof(MoveAuthorMediaBatchCommand) ||
            type == typeof(RenameFilesCommand) || type == typeof(RenameAuthorCommand) ||
            type == typeof(ConvertBookFilesCommand) || type == typeof(ConvertAuthorCommand) ||
            type == typeof(RetagFilesCommand) || type == typeof(RetagAuthorCommand)) && config?.AllowReplacingAndMovingLibraryFiles != true;

        internal static bool KeepsMissingFileCompanions(DeleteMediaFileReason reason, IConfigService config) =>
            reason == DeleteMediaFileReason.MissingFromDisk && config?.AllowReplacingAndMovingLibraryFiles != true;

        internal static void RequireAllowed(IConfigService config)
        {
            if (config?.AllowReplacingAndMovingLibraryFiles != true)
            {
                throw new InvalidOperationException(DisabledMessage);
            }
        }
    }
}
