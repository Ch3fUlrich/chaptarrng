using System.Collections.Generic;
using System.Linq;
using NzbDrone.Common.Extensions;
using NzbDrone.Core.Books.Commands;

namespace Chaptarr.Api.V1.Author
{
    public partial class AuthorEditorController
    {
        private void QueueAuthorMoves(AuthorEditorResource resource, List<BulkMoveAuthor> audiobookMoves, List<BulkMoveAuthor> ebookMoves)
        {
            if (resource.MoveFiles)
            {
                if (resource.AudiobookRootFolderPath.IsNotNullOrWhiteSpace() && audiobookMoves.Any())
                {
                    _commandQueueManager.Push(new BulkMoveAuthorCommand
                    {
                        DestinationRootFolder = resource.AudiobookRootFolderPath,
                        Author = audiobookMoves
                    });
                }

                if (resource.EbookRootFolderPath.IsNotNullOrWhiteSpace() && ebookMoves.Any())
                {
                    _commandQueueManager.Push(new BulkMoveAuthorCommand
                    {
                        DestinationRootFolder = resource.EbookRootFolderPath,
                        Author = ebookMoves
                    });
                }
            }
        }
    }
}
