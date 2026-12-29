using System;
using System.IO;
using System.Net;
using NzbDrone.Common.Disk;
using NzbDrone.Common.Http;
using NzbDrone.Core.Books;
using NzbDrone.Core.Extras.Metadata.Files;
using NzbDrone.Core.MediaFiles;

namespace NzbDrone.Core.Extras.Metadata
{
    public partial class MetadataService
    {
        private bool DownloadImage(Author author, ImageFileResult image)
        {
            return DownloadImage(author, image, author.Path);
        }

        private bool DownloadImage(Author author, ImageFileResult image, string basePath)
        {
            return DownloadImage(author, image, basePath, false);
        }

        private bool DownloadImage(Author author, ImageFileResult image, string basePath, bool overwrite)
        {
            var fullPath = Path.Combine(basePath, image.RelativePath);
            var downloaded = true;

            try
            {
                if (image.Url.StartsWith("http"))
                {
                    downloaded = WriteSidecar(fullPath, path => _httpClient.DownloadFile(image.Url, path));
                }
                else if (_diskProvider.FileExists(image.Url))
                {
                    _diskProvider.CopyFile(image.Url, fullPath, overwrite && CanOverwriteExtraFiles);
                }
                else
                {
                    downloaded = false;
                }

                if (downloaded)
                {
                    _mediaFileAttributeService.SetFilePermissions(fullPath);
                }

                return downloaded;
            }
            catch (Exception ex) when (!CanOverwriteExtraFiles && ex is DestinationAlreadyExistsException or FileAlreadyExistsException)
            {
                LogOccupiedExtraPath(fullPath);
            }
            catch (HttpException ex)
            {
                _logger.Warn(ex, "Couldn't download image {0} for {1}. {2}", image.Url, author, ex.Message);
            }
            catch (WebException ex)
            {
                _logger.Warn(ex, "Couldn't download image {0} for {1}. {2}", image.Url, author, ex.Message);
            }
            catch (Exception ex)
            {
                _logger.Error(ex, "Couldn't download image {0} for {1}", image.Url, author);
            }

            return false;
        }

        private bool SaveMetadataFile(string path, string contents)
        {
            if (!WriteSidecar(path, output => _diskProvider.WriteAllText(output, contents)))
            {
                return false;
            }

            _mediaFileAttributeService.SetFilePermissions(path);
            return true;
        }

        private bool WriteSidecar(string path, Action<string> write)
        {
            if (CanOverwriteExtraFiles)
            {
                write(path);
                return true;
            }

            var temporary = ImportStagingPath.Create(path, "sidecar");
            try
            {
                write(temporary);
                _diskTransferService.TransferFile(temporary, path, TransferMode.Move);
                return true;
            }
            catch (Exception ex) when (ex is DestinationAlreadyExistsException or FileAlreadyExistsException)
            {
                LogOccupiedExtraPath(path);
                return false;
            }
            finally
            {
                _diskProvider.DeleteFile(temporary);
            }
        }
    }
}
