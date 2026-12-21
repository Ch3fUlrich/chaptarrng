using System;
using Chaptarr.Http;
using Microsoft.AspNetCore.Mvc;
using NzbDrone.Core.Configuration;
using NzbDrone.Core.Configuration.Events;
using NzbDrone.Core.Download.GrabBudget;
using NzbDrone.Core.Messaging.Events;

namespace Chaptarr.Api.V1.GrabBudget
{
    [V1ApiController("grabbudget/status")]
    public class GrabBudgetStatusController : Controller
    {
        private readonly IGrabBudgetService _grabBudgetService;
        private readonly IConfigService _configService;
        private readonly IEventAggregator _eventAggregator;

        public GrabBudgetStatusController(IGrabBudgetService grabBudgetService, IConfigService configService, IEventAggregator eventAggregator)
        {
            _grabBudgetService = grabBudgetService;
            _configService = configService;
            _eventAggregator = eventAggregator;
        }

        [HttpGet]
        public GrabBudgetStatusResource GetStatus()
        {
            return BuildStatus();
        }

        // Explicit on/off switch. Only the fields present in the body change; all limits stay as configured.
        [HttpPut]
        public GrabBudgetStatusResource SetStatus([FromBody] GrabBudgetStatusUpdateResource update)
        {
            if (update?.Enabled != null)
            {
                _grabBudgetService.SetEnabled(update.Enabled.Value);
            }

            if (update?.DryRun != null)
            {
                _grabBudgetService.SetDryRun(update.DryRun.Value);
            }

            if (update?.Enabled != null)
            {
                _eventAggregator.PublishEvent(new ConfigSavedEvent());
            }

            return BuildStatus();
        }

        private GrabBudgetStatusResource BuildStatus()
        {
            return new GrabBudgetStatusResource
            {
                Enabled = _configService.GrabBudgetEnabled,
                DryRun = _configService.GrabBudgetDryRun,
                GrabsInLastDay = _grabBudgetService.GrabsInLastDay(DateTime.UtcNow),
                MaxPerDay = _configService.GrabBudgetMaxPerDay,
                MaxPerRun = _configService.GrabBudgetMaxPerRun,
                MaxActiveQueue = _configService.GrabBudgetMaxActiveQueue
            };
        }
    }
}
