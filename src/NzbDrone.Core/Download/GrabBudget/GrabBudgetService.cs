using System;
using System.Collections.Generic;
using NLog;
using NzbDrone.Core.Configuration;
using NzbDrone.Core.Lifecycle;
using NzbDrone.Core.Messaging.Events;
using NzbDrone.Core.Queue;

namespace NzbDrone.Core.Download.GrabBudget
{
    public interface IGrabBudgetService
    {
        int GrabsInLastDay(DateTime utcNow);
        void RecordGrab(DateTime? grabbedAt = null);
        (GrabBudgetResult Budget, GrabBudgetReservation Reservation) ReserveGrab(int grabbedThisRun, int activeQueueCount, bool interactive = false);
        void Prune(DateTime? utcNow = null);
        GrabBudgetResult CheckBudget(int grabbedThisRun, int activeQueueCount, DateTime? utcNow = null, int additionalDailyGrabs = 0);
        void RecordBatch(int grabbed, int skipped, int failed, GrabBudgetStopReason stopReason, DateTime? startedAt = null, string details = null);
        void RecordBatch(GrabBudgetBatch batch);
        void PruneBatches(DateTime? utcNow = null);
        List<GrabBudgetBatch> GetLatestBatches(int count = 20);
        GrabBudgetResult CheckInteractive(int activeQueueCount, DateTime? utcNow = null);
        void RecordInteractiveGrab(DateTime? grabbedAt = null);
        void SetEnabled(bool enabled);
        void SetDryRun(bool dryRun);
    }

    public partial class GrabBudgetService : IGrabBudgetService, IHandle<ApplicationStartedEvent>, IHandle<QueueUpdatedEvent>
    {
        public static readonly TimeSpan RollingWindow = TimeSpan.FromHours(24);
        public static readonly TimeSpan BatchRetentionWindow = TimeSpan.FromDays(30);

        private readonly IGrabBudgetLogRepository _repository;
        private readonly IGrabBudgetBatchRepository _batchRepository;
        private readonly IConfigService _configService;
        private readonly IGrabBudgetClock _clock;
        private readonly Logger _logger;
        private readonly IQueueService _queueService;

        public GrabBudgetService(IGrabBudgetLogRepository repository,
                                 IConfigService configService,
                                 IGrabBudgetClock clock,
                                 Logger logger,
                                 IGrabBudgetBatchRepository batchRepository = null, IQueueService queueService = null)
        {
            _repository = repository;
            _configService = configService;
            _clock = clock;
            _logger = logger;
            _batchRepository = batchRepository;
            _queueService = queueService;
        }

        public int GrabsInLastDay(DateTime utcNow)
        {
            return _repository.Since(utcNow - RollingWindow).Count;
        }

        public void RecordGrab(DateTime? grabbedAt = null)
        {
            var at = grabbedAt ?? _clock.UtcNow;

            lock (ReservationLock)
            {
                _repository.Insert(new GrabBudgetLog { GrabbedAt = at });
                Prune(at);
            }
        }

        public void Prune(DateTime? utcNow = null)
        {
            var now = utcNow ?? _clock.UtcNow;

            _repository.DeleteBefore(now - RollingWindow);
        }

        // additionalDailyGrabs: grabs of this run that are not persisted yet (dry run counts its would-grabs here).
        public GrabBudgetResult CheckBudget(int grabbedThisRun, int activeQueueCount, DateTime? utcNow = null, int additionalDailyGrabs = 0)
        {
            if (!_configService.GrabBudgetEnabled)
            {
                return GrabBudgetResult.Allow();
            }

            var now = utcNow ?? _clock.UtcNow;
            var maxPerRun = _configService.GrabBudgetMaxPerRun;
            var maxPerDay = _configService.GrabBudgetMaxPerDay;
            var maxActiveQueue = _configService.GrabBudgetMaxActiveQueue;

            if (maxPerRun > 0 && grabbedThisRun >= maxPerRun)
            {
                return GrabBudgetResult.Block(
                    GrabBudgetStopReason.MaxPerRunReached,
                    $"Grab budget per-run limit reached ({grabbedThisRun}/{maxPerRun}).");
            }

            if (maxPerDay > 0 && GrabsInLastDay(now) + additionalDailyGrabs >= maxPerDay)
            {
                return GrabBudgetResult.Block(
                    GrabBudgetStopReason.MaxPerDayReached,
                    $"Grab budget daily limit reached ({maxPerDay} grabs in the last 24 hours).");
            }

            if (maxActiveQueue > 0 && activeQueueCount >= maxActiveQueue)
            {
                return GrabBudgetResult.Block(
                    GrabBudgetStopReason.MaxActiveQueueReached,
                    $"Grab budget queue ceiling reached ({activeQueueCount}/{maxActiveQueue} active).");
            }

            return GrabBudgetResult.Allow();
        }

        public void RecordBatch(int grabbed, int skipped, int failed, GrabBudgetStopReason stopReason, DateTime? startedAt = null, string details = null)
        {
            var batch = new GrabBudgetBatch
            {
                StartedAt = startedAt ?? _clock.UtcNow,
                Grabbed = grabbed,
                Skipped = skipped,
                Failed = failed,
                StopReason = stopReason,
                Details = details
            };

            RecordBatch(batch);
        }

        public void RecordBatch(GrabBudgetBatch batch)
        {
            if (batch == null)
            {
                return;
            }

            if (batch.StartedAt == default)
            {
                batch.StartedAt = _clock.UtcNow;
            }

            if (_batchRepository != null)
            {
                _batchRepository.Insert(batch);
                PruneBatches(batch.StartedAt);
            }
        }

        public void PruneBatches(DateTime? utcNow = null)
        {
            var now = utcNow ?? _clock.UtcNow;

            _batchRepository?.DeleteBefore(now - BatchRetentionWindow);
        }

        public List<GrabBudgetBatch> GetLatestBatches(int count = 20)
        {
            return _batchRepository?.Latest(count) ?? new List<GrabBudgetBatch>();
        }

        // Interactive (UI) grabs only count against the budget when the operator opted in.
        public GrabBudgetResult CheckInteractive(int activeQueueCount, DateTime? utcNow = null)
        {
            if (!_configService.GrabBudgetEnabled || !_configService.GrabBudgetApplyToInteractive)
            {
                return GrabBudgetResult.Allow();
            }

            return CheckBudget(0, activeQueueCount, utcNow);
        }

        public void RecordInteractiveGrab(DateTime? grabbedAt = null)
        {
            if (_configService.GrabBudgetEnabled && _configService.GrabBudgetApplyToInteractive)
            {
                RecordGrab(grabbedAt);
            }
        }

        // Explicit single-field switches: unlike a full config PUT they cannot reset any other budget setting.
        public void SetEnabled(bool enabled)
        {
            _configService.GrabBudgetEnabled = enabled;
        }

        public void SetDryRun(bool dryRun)
        {
            _configService.GrabBudgetDryRun = dryRun;
        }
    }
}
