using System;
using System.IO;
using NzbDrone.Common.EnsureThat;
using NzbDrone.Common.Extensions;

namespace NzbDrone.Common.Disk
{
    public partial class DiskTransferService
    {
        public TransferMode TransferFile(string sourcePath, string targetPath, TransferMode mode, bool overwrite = false) =>
            TransferFile(sourcePath, targetPath, mode, overwrite, null);

        public TransferMode StageFile(string source, string stagingPath, string finalPath) =>
            TransferFile(source, stagingPath, TransferMode.Copy, false, ResolveRealParentPath(finalPath));

        private TransferMode TransferFile(string sourcePath, string targetPath, TransferMode mode, bool overwrite, string publicationKey)
        {
            Ensure.That(sourcePath, () => sourcePath).IsValidPath(PathValidationType.CurrentOs);
            Ensure.That(targetPath, () => targetPath).IsValidPath(PathValidationType.CurrentOs);

            sourcePath = ResolveRealParentPath(sourcePath);
            targetPath = ResolveRealParentPath(targetPath);

            _logger.Debug("{0} [{1}] > [{2}]", mode, sourcePath, targetPath);

            var originalSize = _diskProvider.GetFileSize(sourcePath);

            if (sourcePath == targetPath)
            {
                throw new IOException(string.Format("Source and destination can't be the same {0}", sourcePath));
            }

            if (sourcePath.PathEquals(targetPath, StringComparison.InvariantCultureIgnoreCase))
            {
                if (mode.HasFlag(TransferMode.HardLink) || mode.HasFlag(TransferMode.Copy))
                {
                    throw new IOException(string.Format("Source and destination can't be the same {0}", sourcePath));
                }

                if (mode.HasFlag(TransferMode.Move))
                {
                    var tempPath = sourcePath + ".backup~";

                    _diskProvider.MoveFile(sourcePath, tempPath, true);
                    try
                    {
                        ClearTargetPath(sourcePath, targetPath, overwrite);

                        _diskProvider.MoveFile(tempPath, targetPath);

                        return TransferMode.Move;
                    }
                    catch
                    {
                        RollbackMove(sourcePath, tempPath);
                        throw;
                    }
                }

                return TransferMode.None;
            }

            using var publication = overwrite ? null : new NewFilePublication(targetPath, publicationKey ?? targetPath);
            if (overwrite && sourcePath.GetParentPath() == targetPath.GetParentPath())
            {
                if (mode.HasFlag(TransferMode.Move))
                {
                    TryMoveFileVerified(sourcePath, targetPath, originalSize);
                    return TransferMode.Move;
                }
            }

            if (sourcePath.IsParentPath(targetPath))
            {
                throw new IOException(string.Format("Destination cannot be a child of the source [{0}] => [{1}]", sourcePath, targetPath));
            }

            ClearTargetPath(sourcePath, targetPath, overwrite);

            var hardlinkFallbackToCopy = false;

            if (mode.HasFlag(TransferMode.HardLink))
            {
                var createdHardlink = _diskProvider.TryCreateHardLink(sourcePath, targetPath);
                if (createdHardlink)
                {
                    _logger.Debug("Hardlink created [{0}] > [{1}]", sourcePath, targetPath);
                    return TransferMode.HardLink;
                }

                if (!mode.HasFlag(TransferMode.Copy))
                {
                    throw new IOException("Hardlinking from '" + sourcePath + "' to '" + targetPath + "' failed.");
                }

                hardlinkFallbackToCopy = true;
            }

            // Adjust the transfer mode depending on the filesystems
            var sourceMount = _diskProvider.GetMount(sourcePath);
            var targetMount = _diskProvider.GetMount(targetPath);

            var isSameMount = sourceMount != null && targetMount != null && sourceMount.RootDirectory == targetMount.RootDirectory;

            var sourceDriveFormat = sourceMount?.DriveFormat ?? string.Empty;
            var targetDriveFormat = targetMount?.DriveFormat ?? string.Empty;

            var isCifs = targetDriveFormat == "cifs";
            var isBtrfs = sourceDriveFormat == "btrfs" && targetDriveFormat == "btrfs";
            var isZfs = sourceDriveFormat == "zfs" && targetDriveFormat == "zfs";

            if (mode.HasFlag(TransferMode.Copy))
            {
                if (isBtrfs || isZfs)
                {
                    if (publication == null && _diskProvider.TryCreateRefLink(sourcePath, targetPath))
                    {
                        if (hardlinkFallbackToCopy)
                        {
                            _logger.Info("Hardlink failed for [{0}] > [{1}], created reflink instead. Source mount: {2} ({3}); target mount: {4} ({5}).",
                                sourcePath,
                                targetPath,
                                DescribeMountRoot(sourceMount),
                                DescribeDriveFormat(sourceDriveFormat),
                                DescribeMountRoot(targetMount),
                                DescribeDriveFormat(targetDriveFormat));
                        }

                        return TransferMode.Copy;
                    }
                }

                if (hardlinkFallbackToCopy)
                {
                    _logger.Info("Hardlink failed for [{0}] > [{1}], copying file instead. Source mount: {2} ({3}); target mount: {4} ({5}).",
                        sourcePath,
                        targetPath,
                        DescribeMountRoot(sourceMount),
                        DescribeDriveFormat(sourceDriveFormat),
                        DescribeMountRoot(targetMount),
                        DescribeDriveFormat(targetDriveFormat));
                }

                if (publication == null)
                {
                    TryCopyFileVerified(sourcePath, targetPath, originalSize);
                }
                else
                {
                    publication.Copy(_diskProvider, sourcePath, originalSize, isBtrfs || isZfs);
                }

                return TransferMode.Copy;
            }

            if (mode.HasFlag(TransferMode.Move))
            {
                if (publication != null)
                {
                    if (File.ResolveLinkTarget(sourcePath, false) == null && NoReplaceRename.Try(sourcePath, targetPath))
                    {
                        return TransferMode.Move;
                    }

                    if (!_diskProvider.TryCreateHardLink(sourcePath, targetPath))
                    {
                        publication.Copy(_diskProvider, sourcePath, originalSize, isBtrfs || isZfs);
                    }

                    _diskProvider.DeleteFile(sourcePath);
                    return TransferMode.Move;
                }

                if (isBtrfs || isZfs)
                {
                    if (isSameMount && _diskProvider.TryRenameFile(sourcePath, targetPath))
                    {
                        _logger.Trace("Renamed [{0}] to [{1}].", sourcePath, targetPath);
                        return TransferMode.Move;
                    }

                    if (_diskProvider.TryCreateRefLink(sourcePath, targetPath))
                    {
                        _logger.Trace("Reflink successful, deleting source [{0}].", sourcePath);
                        _diskProvider.DeleteFile(sourcePath);
                        return TransferMode.Move;
                    }
                }

                if (isCifs && !isSameMount)
                {
                    _logger.Trace("On cifs mount. Starting verified copy [{0}] to [{1}].", sourcePath, targetPath);
                    TryCopyFileVerified(sourcePath, targetPath, originalSize);
                    _logger.Trace("Copy successful, deleting source [{0}].", sourcePath);
                    _diskProvider.DeleteFile(sourcePath);
                    return TransferMode.Move;
                }

                TryMoveFileVerified(sourcePath, targetPath, originalSize);
                return TransferMode.Move;
            }

            return TransferMode.None;
        }
    }
}
