using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using NzbDrone.Common.EnsureThat;
using NzbDrone.Common.Extensions;

namespace NzbDrone.Common.Disk
{
    public partial interface IDiskTransferService
    {
        TransferMode MoveFolderToNewPath(string sourcePath, string targetPath);
        TransferMode MoveFolderToNewPath(string sourcePath, string targetPath, Action commit) =>
            throw new NotSupportedException("This transfer service cannot roll back a folder move after a commit failure.");
    }

    public partial class DiskTransferService
    {
        public TransferMode MoveFolderToNewPath(string sourcePath, string targetPath) =>
            MoveFolderToNewPath(sourcePath, targetPath, null);

        public TransferMode MoveFolderToNewPath(string sourcePath, string targetPath, Action commit)
        {
            Ensure.That(sourcePath, () => sourcePath).IsValidPath(PathValidationType.CurrentOs);
            Ensure.That(targetPath, () => targetPath).IsValidPath(PathValidationType.CurrentOs);
            sourcePath = ResolveRealParentPath(sourcePath);
            targetPath = ResolveRealParentPath(targetPath);
            if (sourcePath.PathEquals(targetPath) || sourcePath.IsParentPath(targetPath))
            {
                throw new IOException($"Cannot move '{sourcePath}' into '{targetPath}'.");
            }

            RequireNewMovePath(targetPath);
            var folders = new List<(string Source, string Target)> { (sourcePath, targetPath) };
            var files = new List<(string Source, string Target, long Size)>();
            for (var index = 0; index < folders.Count; index++)
            {
                var (source, target) = folders[index];
                RequireNewMovePath(target);
                folders.AddRange(_diskProvider.GetDirectoryInfos(source).Where(folder => !ShouldIgnore(folder))
                    .Select(folder => (folder.FullName, Path.Combine(target, folder.Name))));
                files.AddRange(_diskProvider.GetFileInfos(source).Where(file => !ShouldIgnore(file))
                    .Select(file => (file.FullName, Path.Combine(target, file.Name), file.Length)));
            }

            foreach (var file in files)
            {
                RequireNewMovePath(file.Target);
            }

            var targetMount = _diskProvider.GetMount(targetPath);
            var sourceMounts = folders.ToDictionary(folder => folder.Source, folder => _diskProvider.GetMount(folder.Source), PathEqualityComparer.Instance);
            var transfers = files.Select(file =>
            {
                var mount = sourceMounts[Path.GetDirectoryName(file.Source)];
                return (file.Source, file.Target, file.Size,
                    RequiresSpace: mount == null || targetMount == null || mount.RootDirectory != targetMount.RootDirectory,
                    CrossMount: mount != null && targetMount != null && mount.RootDirectory != targetMount.RootDirectory);
            }).ToArray();
            var required = transfers.Where(file => file.RequiresSpace).Sum(file => file.Size);
            var available = required > 0 ? _diskProvider.GetAvailableSpace(Path.GetDirectoryName(targetPath)) : null;
            if (available.HasValue && available.Value < required)
            {
                throw new IOException($"Moving '{sourcePath}' to '{targetPath}' requires {required} bytes; {available} are available.");
            }

            var moved = new Stack<(string Source, string Target, long Size, bool CrossMount)>();
            var created = new Stack<string>();
            try
            {
                foreach (var (source, target) in folders)
                {
                    RequireNewMovePath(target);
                    _diskProvider.CreateFolder(target);
                    created.Push(target);
                    _diskProvider.CopyPermissions(source, target);
                }

                foreach (var file in transfers)
                {
                    MoveAuthorEntry(file.Source, file.Target, file.Size, file.CrossMount);
                    moved.Push((file.Source, file.Target, file.Size, file.CrossMount));
                }

                commit?.Invoke();
            }
            catch (Exception moveError)
            {
                var rollbackErrors = new List<Exception>();
                foreach (var file in moved)
                {
                    try
                    {
                        MoveAuthorEntry(file.Target, file.Source, file.Size, file.CrossMount);
                    }
                    catch (Exception rollbackError) when (rollbackError is IOException or UnauthorizedAccessException or FileAlreadyExistsException)
                    {
                        rollbackErrors.Add(rollbackError);
                    }
                }

                if (rollbackErrors.Count > 0)
                {
                    throw new IOException($"Failed to move and roll back the author from '{sourcePath}' to '{targetPath}'. Check both folders.",
                        new AggregateException(new[] { moveError }.Concat(rollbackErrors)));
                }

                foreach (var folder in created)
                {
                    RemoveEmptyMoveFolder(folder);
                }

                throw;
            }

            foreach (var (source, _) in Enumerable.Reverse(folders))
            {
                RemoveEmptyMoveFolder(source);
            }

            return TransferMode.Move;
        }

        private void MoveAuthorEntry(string source, string target, long size, bool crossMount)
        {
            if (!crossMount)
            {
                _diskProvider.MoveFile(source, target);
                return;
            }

            var temporary = Path.Combine(Path.GetDirectoryName(target), $".chaptarr-author-move-{Guid.NewGuid():N}");
            var installed = false;
            try
            {
                _diskProvider.CopyFile(source, temporary);
                if (_diskProvider.GetFileSize(temporary) != size)
                {
                    throw new IOException($"Incomplete copy of '{source}' for author move to '{target}'.");
                }

                _diskProvider.MoveFile(temporary, target);
                installed = true;
                _diskProvider.DeleteFile(source);
            }
            catch (Exception moveError) when (moveError is IOException or UnauthorizedAccessException or FileAlreadyExistsException)
            {
                try
                {
                    if (installed && !_diskProvider.FileExistsCanonical(source))
                    {
                        throw new IOException($"The source '{source}' could not be verified. The completed copy remains at '{target}'.");
                    }

                    File.Delete(installed ? target : temporary);
                }
                catch (Exception rollbackError) when (rollbackError is IOException or UnauthorizedAccessException or FileAlreadyExistsException)
                {
                    throw new IOException($"Could not reverse the author transfer from '{source}' to '{target}'.",
                        new AggregateException(moveError, rollbackError));
                }

                throw;
            }
        }

        private void RequireNewMovePath(string path)
        {
            if (_diskProvider.FolderExists(path) || _diskProvider.FileExists(path))
            {
                throw new IOException($"Destination '{path}' already exists. Choose a new author folder.");
            }
        }

        private void RemoveEmptyMoveFolder(string path)
        {
            try
            {
                Directory.Delete(path);
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
            {
                _logger.Debug(ex, "Could not remove author move folder '{0}'.", path);
            }
        }

        private static string DescribeMountRoot(IMount mount) =>
            mount != null && !string.IsNullOrWhiteSpace(mount.RootDirectory) ? mount.RootDirectory : "unknown";

        private static string DescribeDriveFormat(string driveFormat) =>
            !string.IsNullOrWhiteSpace(driveFormat) ? driveFormat : "unknown";
    }
}
