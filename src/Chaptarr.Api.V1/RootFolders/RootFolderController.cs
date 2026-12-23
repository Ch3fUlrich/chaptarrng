using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Chaptarr.Http;
using Chaptarr.Http.REST;
using FluentValidation;
using Microsoft.AspNetCore.Mvc;
using NzbDrone.Common;
using NzbDrone.Common.Extensions;
using NzbDrone.Common.Http;
using NzbDrone.Core.Books;
using NzbDrone.Core.Books.Calibre;
using NzbDrone.Core.Configuration;
using NzbDrone.Core.Localization;
using NzbDrone.Core.MediaFiles;
using NzbDrone.Core.RootFolders;
using NzbDrone.Core.Validation;
using NzbDrone.Core.Validation.Paths;
using NzbDrone.Http.REST.Attributes;
using NzbDrone.SignalR;

namespace Chaptarr.Api.V1.RootFolders
{
    [V1ApiController]
    public class RootFolderController : RestControllerWithSignalR<RootFolderResource, RootFolder>
    {
        private readonly IRootFolderService _rootFolderService;
        private readonly IRootFolderScanService _rootFolderScanService;
        private readonly IAuthorService _authorService;
        private readonly IMediaFileService _mediaFileService;
        private readonly ICalibreProxy _calibreProxy;
        private readonly IConfigService _configService;
        private readonly ILocalizationService _localizationService;

        public RootFolderController(IRootFolderService rootFolderService,
                                IRootFolderScanService rootFolderScanService,
                                IAuthorService authorService,
                                ICalibreProxy calibreProxy,
                                IConfigService configService,
                                ILocalizationService localizationService,
                                IBroadcastSignalRMessage signalRBroadcaster,
                                RecycleBinValidator recycleBinValidator,
                                RootFolderValidator rootFolderValidator,
                                PathExistsValidator pathExistsValidator,
                                MappedNetworkDriveValidator mappedNetworkDriveValidator,
                                StartupFolderValidator startupFolderValidator,
                                SystemFolderValidator systemFolderValidator,
                                FolderWritableValidator folderWritableValidator,
                                FolderReadableValidator folderReadableValidator,
                                QualityProfileExistsValidator qualityProfileExistsValidator,
                                MetadataProfileExistsValidator metadataProfileExistsValidator,
                                IMediaFileService mediaFileService = null)
            : base(signalRBroadcaster)
        {
            _rootFolderService = rootFolderService;
            _rootFolderScanService = rootFolderScanService;
            _authorService = authorService;
            _mediaFileService = mediaFileService;
            _calibreProxy = calibreProxy;
            _configService = configService;
            _localizationService = localizationService;

            SharedValidator.RuleFor(c => c.FolderType)
                .Must(value => Enum.IsDefined(typeof(FolderType), value))
                .WithMessage("Invalid folder type. Valid values are 0 (Mixed), 1 (Audiobook), 2 (Ebook)");

            SharedValidator.RuleFor(c => c.Path)
                .Cascade(CascadeMode.Stop)
                .IsValidPath()
                .SetValidator(mappedNetworkDriveValidator)
                .SetValidator(startupFolderValidator)
                .SetValidator(recycleBinValidator)
                .SetValidator(pathExistsValidator)
                .SetValidator(systemFolderValidator)
                .SetValidator(folderReadableValidator)
                .SetValidator(folderWritableValidator);

            PostValidator.RuleFor(c => c.Path)
                .SetValidator(rootFolderValidator);

            PostValidator.RuleFor(c => c)
                .Must(HasAtLeastOneConfiguredMediaSide)
                .WithMessage("Mixed root folders must configure at least one media type with quality and metadata profiles");

            AddMediaSettingsValidation(BookMediaType.Audiobook, qualityProfileExistsValidator, metadataProfileExistsValidator);
            AddMediaSettingsValidation(BookMediaType.Ebook, qualityProfileExistsValidator, metadataProfileExistsValidator);

            SharedValidator.RuleFor(c => c)
                .Must(x => CalibreLibraryOnlyUsedOnce(x))
                .When(x => x.IsCalibreLibrary)
                .WithMessage("Calibre library is already configured as a root folder");

            SharedValidator.RuleFor(c => c.Name)
                .NotEmpty();

            SharedValidator.RuleFor(c => c.Host).ValidHost().When(x => x.IsCalibreLibrary);
            SharedValidator.RuleFor(c => c.Port).InclusiveBetween(1, 65535).When(x => x.IsCalibreLibrary);
            SharedValidator.RuleFor(c => c.UrlBase).ValidUrlBase().When(c => c.UrlBase.IsNotNullOrWhiteSpace());
            SharedValidator.RuleFor(c => c.Username).NotEmpty().When(c => c.IsCalibreLibrary && !string.IsNullOrWhiteSpace(c.Password));
            PostValidator.RuleFor(c => c.Password).NotEmpty().When(c => c.IsCalibreLibrary && !string.IsNullOrWhiteSpace(c.Username));

            SharedValidator.RuleFor(c => c.OutputFormat).Must(x => x.Split(',').All(y => Enum.TryParse<CalibreFormat>(y, true, out _))).When(x => x.OutputFormat.IsNotNullOrWhiteSpace()).WithMessage("Invalid output formats");
            SharedValidator.RuleFor(c => c.OutputProfile).IsEnumName(typeof(CalibreProfile));
        }

        private void AddMediaSettingsValidation(
            BookMediaType mediaType,
            QualityProfileExistsValidator qualityProfileExistsValidator,
            MetadataProfileExistsValidator metadataProfileExistsValidator)
        {
            var mediaLabel = mediaType == BookMediaType.Audiobook ? "audiobook" : "ebook";

            PostValidator.RuleFor(resource => RootFolderResourceMapper.GetQualityProfileId(resource, mediaType))
                .Cascade(CascadeMode.Stop)
                .NotNull()
                .WithMessage($"A {mediaLabel} quality profile is required")
                .GreaterThan(0)
                .WithMessage($"A valid {mediaLabel} quality profile is required")
                .SetValidator(qualityProfileExistsValidator)
                .When(resource => RequiresMediaSettings(resource, mediaType))
                .WithName($"{mediaLabel}QualityProfileId");

            PostValidator.RuleFor(resource => RootFolderResourceMapper.GetMetadataProfileId(resource, mediaType))
                .Cascade(CascadeMode.Stop)
                .NotNull()
                .WithMessage($"An {mediaLabel} metadata profile is required")
                .GreaterThan(0)
                .WithMessage($"A valid {mediaLabel} metadata profile is required")
                .SetValidator(metadataProfileExistsValidator)
                .When(resource => RequiresMediaSettings(resource, mediaType))
                .WithName($"{mediaLabel}MetadataProfileId");
        }

        private static bool HasAtLeastOneConfiguredMediaSide(RootFolderResource resource)
        {
            return resource?.FolderType != (int)FolderType.Mixed ||
                   RootFolderResourceMapper.HasAnyMediaTypeSettings(resource, BookMediaType.Audiobook) ||
                   RootFolderResourceMapper.HasAnyMediaTypeSettings(resource, BookMediaType.Ebook);
        }

        private static bool RequiresMediaSettings(RootFolderResource resource, BookMediaType mediaType)
        {
            if (resource == null)
            {
                return false;
            }

            if (!Enum.IsDefined(typeof(FolderType), resource.FolderType))
            {
                return false;
            }

            var folderType = (FolderType)resource.FolderType;
            if (folderType == FolderType.Audiobook)
            {
                return mediaType == BookMediaType.Audiobook;
            }

            if (folderType == FolderType.Ebook)
            {
                return mediaType == BookMediaType.Ebook;
            }

            return folderType == FolderType.Mixed &&
                   RootFolderResourceMapper.HasAnyMediaTypeSettings(resource, mediaType);
        }

        private bool CalibreLibraryOnlyUsedOnce(RootFolderResource settings)
        {
            var newUri = GetLibraryUri(settings);
            return !_rootFolderService.All().Exists(x => x.Id != settings.Id &&
                                                    x.CalibreSettings != null &&
                                                    GetLibraryUri(x.CalibreSettings) == newUri);
        }

        private string GetLibraryUri(RootFolderResource settings)
        {
            return HttpUri.CombinePath(HttpRequestBuilder.BuildBaseUrl(settings.UseSsl, settings.Host, settings.Port, settings.UrlBase), settings.Library);
        }

        private string GetLibraryUri(CalibreSettings settings)
        {
            return HttpUri.CombinePath(HttpRequestBuilder.BuildBaseUrl(settings.UseSsl, settings.Host, settings.Port, settings.UrlBase), settings.Library);
        }

        protected override RootFolderResource GetResourceById(int id)
        {
            var rootFolders = _rootFolderService.All();
            var model = _rootFolderService.Get(id);
            var authors = _authorService.GetAllAuthors(bypassCache: true);

            return model.ToResource(
                rootFolders,
                _configService.DefaultAudiobookRootFolderPath,
                _configService.DefaultEbookRootFolderPath,
                AnyAuthorAssignedToPath(model.Path, authors));
        }

        private static bool AnyAuthorAssignedToPath(string path, IEnumerable<NzbDrone.Core.Books.Author> authors)
        {
            return authors.Any(author =>
                PathsEqual(author.AudiobookRootFolderPath, path) ||
                PathsEqual(author.EbookRootFolderPath, path) ||
                IsPathWithinRoot(author.Path, path) ||
                IsPathWithinRoot(author.AudiobookPath, path) ||
                IsPathWithinRoot(author.EbookPath, path));
        }

        [RestPostById]
        public ActionResult<RootFolderResource> CreateRootFolder([FromBody] RootFolderResource rootFolderResource)
        {
            var model = rootFolderResource.ToModel();

            if (model.IsCalibreLibrary)
            {
                _calibreProxy.Test(model.CalibreSettings);
            }

            return Created(_rootFolderService.Add(model).Id);
        }

        [RestPutById]
        public ActionResult<RootFolderResource> UpdateRootFolder([FromBody] RootFolderResource rootFolderResource)
        {
            var model = rootFolderResource.ToModel();

            var existingRootFolder = _rootFolderService.Get(model.Id);
            var pathChanged = existingRootFolder.Path.PathNotEquals(model.Path);

            if (pathChanged && _rootFolderService.All().Any(folder =>
                    folder.Id != model.Id && folder.Path.PathEquals(model.Path)))
            {
                throw new BadRequestException($"Root folder '{model.Path}' is already configured");
            }

            // Keep the original spelling for semantically equivalent paths such as trailing
            // slash or case differences. A real path change rebases the saved library records
            // after the new root has passed the normal existence and write checks.
            if (!pathChanged)
            {
                model.Path = existingRootFolder.Path;
            }

            var pathChange = pathChanged
                ? PrepareRootFolderPathChange(existingRootFolder.Path, model.Path)
                : null;

            // A single-media root becoming Mixed only widens what the existing assignments may contain.
            // Every other type change can invalidate an assigned media path and remains fail-closed.
            if (existingRootFolder.FolderType != model.FolderType &&
                model.FolderType != FolderType.Mixed)
            {
                var hasAssignedAuthors = AnyAuthorAssignedToPath(
                    existingRootFolder.Path,
                    _authorService.GetAllAuthors(bypassCache: true));

                if (hasAssignedAuthors)
                {
                    throw new BadRequestException(_localizationService.GetLocalizedString("RootFolderTypeChangeAssignedMessage"));
                }
            }

            if (model.IsCalibreLibrary)
            {
                if (model.CalibreSettings != null &&
                    !string.IsNullOrWhiteSpace(model.CalibreSettings.Username) &&
                    string.IsNullOrWhiteSpace(rootFolderResource.Password) &&
                    existingRootFolder.CalibreSettings != null)
                {
                    model.CalibreSettings.Password = existingRootFolder.CalibreSettings.Password;
                }

                _calibreProxy.Test(model.CalibreSettings);
            }

            _rootFolderService.Update(model);

            if (pathChange != null)
            {
                ApplyRootFolderPathChange(pathChange);

                if (PathsEqual(_configService.DefaultAudiobookRootFolderPath, existingRootFolder.Path))
                {
                    _configService.DefaultAudiobookRootFolderPath = model.Path;
                }

                if (PathsEqual(_configService.DefaultEbookRootFolderPath, existingRootFolder.Path))
                {
                    _configService.DefaultEbookRootFolderPath = model.Path;
                }
            }

            return Accepted(model.Id);
        }

        [HttpGet]
        public List<RootFolderResource> GetRootFolders([FromQuery] string mediaType = null)
        {
            var allRootFolders = _rootFolderService.AllWithSpaceStats();
            var rootFolders = RootFolderMediaTypeFilter.Filter(allRootFolders, mediaType);
            var authors = _authorService.GetAllAuthors(bypassCache: true);

            return rootFolders.ToResource(
                allRootFolders,
                _configService.DefaultAudiobookRootFolderPath,
                _configService.DefaultEbookRootFolderPath,
                folder => AnyAuthorAssignedToPath(folder.Path, authors));
        }

        [RestDeleteById]
        public void DeleteFolder(int id)
        {
            var rootFolder = _rootFolderService.Get(id);
            var authors = _authorService.GetAllAuthors(bypassCache: true);

            var hasIndexedFiles = _mediaFileService?.GetFilesWithBasePath(rootFolder.Path).Count > 0;
            if (AnyAuthorAssignedToPath(rootFolder.Path, authors) || hasIndexedFiles)
            {
                throw new BadRequestException(
                    "Cannot delete a root folder while authors or indexed media files still use it. Edit the root folder path to match the new mount, or reassign those authors first.");
            }

            _rootFolderService.Remove(id);

            if (PathsEqual(_configService.DefaultAudiobookRootFolderPath, rootFolder.Path))
            {
                _configService.DefaultAudiobookRootFolderPath = string.Empty;
            }

            if (PathsEqual(_configService.DefaultEbookRootFolderPath, rootFolder.Path))
            {
                _configService.DefaultEbookRootFolderPath = string.Empty;
            }
        }

        private RootFolderPathChange PrepareRootFolderPathChange(string oldRootPath, string newRootPath)
        {
            if (_mediaFileService == null)
            {
                throw new InvalidOperationException("Media file service is unavailable; root folder paths cannot be changed safely");
            }

            var authors = (_authorService.GetAllAuthors(bypassCache: true) ?? new List<NzbDrone.Core.Books.Author>())
                .Where(author =>
                    PathsEqual(author.AudiobookRootFolderPath, oldRootPath) ||
                    PathsEqual(author.EbookRootFolderPath, oldRootPath) ||
                    IsPathWithinRoot(author.Path, oldRootPath) ||
                    IsPathWithinRoot(author.AudiobookPath, oldRootPath) ||
                    IsPathWithinRoot(author.EbookPath, oldRootPath))
                .ToList();

            foreach (var author in authors)
            {
                if (PathsEqual(author.AudiobookRootFolderPath, oldRootPath))
                {
                    author.AudiobookRootFolderPath = newRootPath;
                }

                if (PathsEqual(author.EbookRootFolderPath, oldRootPath))
                {
                    author.EbookRootFolderPath = newRootPath;
                }

                author.Path = RebasePath(oldRootPath, newRootPath, author.Path);
                author.AudiobookPath = RebasePath(oldRootPath, newRootPath, author.AudiobookPath);
                author.EbookPath = RebasePath(oldRootPath, newRootPath, author.EbookPath);
            }

            var files = new Dictionary<int, BookFile>();
            foreach (var file in _mediaFileService.GetFilesWithBasePath(oldRootPath))
            {
                files[file.Id] = file;
            }

            foreach (var author in authors)
            {
                foreach (var file in _mediaFileService.GetFilesByAuthor(author.Id))
                {
                    files[file.Id] = file;
                }
            }

            var filesToUpdate = new List<BookFile>();
            foreach (var file in files.Values)
            {
                var originalPath = file.Path;
                var originalReplicaPaths = file.ReplicaPaths ?? new List<string>();
                var rebasedPath = RebasePath(oldRootPath, newRootPath, originalPath);
                var rebasedReplicaPaths = originalReplicaPaths
                    .Select(path => RebasePath(oldRootPath, newRootPath, path))
                    .ToList();

                if (!string.Equals(originalPath, rebasedPath, StringComparison.Ordinal) ||
                    !originalReplicaPaths.SequenceEqual(rebasedReplicaPaths, StringComparer.Ordinal))
                {
                    file.Path = rebasedPath;
                    file.ReplicaPaths = rebasedReplicaPaths;
                    filesToUpdate.Add(file);
                }
            }

            var changedFileIds = filesToUpdate.Select(file => file.Id).ToHashSet();
            var destinationPaths = filesToUpdate
                .Where(file => !string.IsNullOrWhiteSpace(file.Path))
                .Select(file => file.Path)
                .Distinct(PathEqualityComparer.Instance)
                .ToList();
            var conflictingFile = destinationPaths.Count == 0
                ? null
                : _mediaFileService.GetFileWithPath(destinationPaths)
                    .FirstOrDefault(file => !changedFileIds.Contains(file.Id));

            if (conflictingFile != null)
            {
                throw new BadRequestException(
                    $"Cannot change the root folder path because a media file is already registered at '{conflictingFile.Path}'");
            }

            return new RootFolderPathChange(authors, filesToUpdate);
        }

        private void ApplyRootFolderPathChange(RootFolderPathChange pathChange)
        {
            if (pathChange.Authors.Count > 0)
            {
                _authorService.UpdateAuthors(pathChange.Authors, useExistingRelativeFolder: true);
            }

            if (pathChange.Files.Count > 0)
            {
                _mediaFileService.Update(pathChange.Files);
            }
        }

        private static string RebasePath(string oldRootPath, string newRootPath, string path)
        {
            if (string.IsNullOrWhiteSpace(path))
            {
                return path;
            }

            if (path.PathEquals(oldRootPath))
            {
                return newRootPath;
            }

            if (!oldRootPath.IsParentPath(path))
            {
                return path;
            }

            var relativePath = oldRootPath.GetRelativePath(path);
            return relativePath.IsNullOrWhiteSpace()
                ? newRootPath
                : Path.Combine(newRootPath, relativePath);
        }

        private static bool PathsEqual(string firstPath, string secondPath)
        {
            return !string.IsNullOrWhiteSpace(firstPath) &&
                   !string.IsNullOrWhiteSpace(secondPath) &&
                   firstPath.PathEquals(secondPath);
        }

        private static bool IsPathWithinRoot(string path, string rootPath)
        {
            return path.IsNotNullOrWhiteSpace() &&
                   (path.PathEquals(rootPath) || rootPath.IsParentPath(path));
        }

        private sealed class RootFolderPathChange
        {
            public RootFolderPathChange(List<NzbDrone.Core.Books.Author> authors, List<BookFile> files)
            {
                Authors = authors;
                Files = files;
            }

            public List<NzbDrone.Core.Books.Author> Authors { get; }
            public List<BookFile> Files { get; }
        }

        [HttpPost("{id}/link-author")]
        public ActionResult<AuthorPathUpdateResource> LinkAuthorToFolder(int id, [FromBody] LinkAuthorRequest request)
        {
            var rootFolder = _rootFolderService.Get(id);
            if (rootFolder == null)
            {
                return NotFound();
            }

            var result = _rootFolderScanService.LinkAuthorToFolder(
                _authorService.GetAuthor(request.AuthorId),
                rootFolder,
                request.FolderPath);

            if (result == null)
            {
                return BadRequest("Failed to link author to folder");
            }

            return Ok(result.ToResource());
        }
    }

    public class LinkAuthorRequest
    {
        public int AuthorId { get; set; }
        public string FolderPath { get; set; }
    }
}
