using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading;
using NLog;
using NzbDrone.Core.Jobs;
using NzbDrone.Core.Messaging.Commands;

namespace NzbDrone.Core.Notifications.AudioBookShelf
{
    public class AudioBookShelfScanBatchService : IExecute<FlushAudioBookShelfScansCommand>
    {
        private readonly AudioBookShelfScanStore _store;
        private readonly INotificationRepository _notifications;
        private readonly IAudioBookShelfProxy _proxy;
        private readonly Logger _logger;

        public AudioBookShelfScanBatchService(AudioBookShelfScanStore store, INotificationRepository notifications,
            IAudioBookShelfProxy proxy, Logger logger)
        {
            _store = store;
            _notifications = notifications;
            _proxy = proxy;
            _logger = logger;
        }

        public void Execute(FlushAudioBookShelfScansCommand message)
        {
            var pending = _store.Pending();
            var definitions = pending.Count == 0 ? [] : _notifications.All().ToDictionary(x => x.Id);
            var purges = new List<(AudioBookShelfScanBatch Batch, AudioBookShelfSettings Settings)>();
            foreach (var batch in pending)
            {
                var settings = definitions.GetValueOrDefault(batch.DefinitionId)?.Settings as AudioBookShelfSettings;
                if (settings == null || !settings.DefersScans)
                {
                    _logger.Info("[abs-batch] dropping pending library {0} for notification {1} (deleted or Immediate)", batch.LibraryId, batch.DefinitionId);
                    _store.Complete(batch, drop: true);
                }
                else if (settings.ScanMode == (int)AudioBookShelfScanMode.LogOnly)
                {
                    var bookIds = batch.BookIds.ToList();
                    _logger.Info("[abs-batch] would scan library {0} ({1} events: import {2}, rename {3}, delete {4}; books {5})",
                        batch.LibraryId, batch.Count, batch.Imports, batch.Renames, batch.Deletes, bookIds.Count == 0 ? "none" : string.Join(", ", bookIds));
                    _store.Complete(batch);
                }
                else if (Send(batch, () => _proxy.ScanLibrary(settings, batch.LibraryId), "scan"))
                {
                    if (settings.RemoveMissingItems && batch.Deletes > 0)
                    {
                        purges.Add((batch, settings));
                    }
                    else
                    {
                        _store.Complete(batch);
                    }
                }
            }

            if (purges.Count > 0)
            {
                // ABS marks missing files asynchronously. Wait once for all successful scans.
                Thread.Sleep(AudioBookShelf.PurgeDelay);
                foreach (var (batch, settings) in purges)
                {
                    if (Send(batch, () => _proxy.RemoveItemsWithIssues(settings, batch.LibraryId), "purge"))
                    {
                        _store.Complete(batch);
                    }
                }
            }
        }

        private bool Send(AudioBookShelfScanBatch batch, Action action, string operation)
        {
            try
            {
                action();
                return true;
            }
            catch (Exception ex)
            {
                _logger.Warn(ex, "[abs-batch] failed to {0} library {1} for notification {2}; keeping batch pending",
                    operation, batch.LibraryId, batch.DefinitionId);
                return false;
            }
        }
    }
}
