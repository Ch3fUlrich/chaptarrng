using Chaptarr.Api.V1.GrabBudget;
using Moq;
using NUnit.Framework;
using NzbDrone.Core.Configuration;
using NzbDrone.Core.Configuration.Events;
using NzbDrone.Core.Download.GrabBudget;
using NzbDrone.Core.HealthCheck;
using NzbDrone.Core.HealthCheck.Checks;
using NzbDrone.Core.Localization;
using NzbDrone.Core.Messaging.Events;

namespace Chaptarr.Core.Test.HealthCheck.Checks
{
    [TestFixture]
    public class MissingSearchDisabledByBudgetCheckFixture
    {
        [TestCase(0, false, HealthCheckResult.Ok)]
        [TestCase(60, true, HealthCheckResult.Ok)]
        [TestCase(60, false, HealthCheckResult.Warning)]
        public void warns_only_when_the_schedule_cannot_run(int interval, bool enabled, HealthCheckResult expected)
        {
            var config = new Mock<IConfigService>();
            config.SetupGet(c => c.MissingBookSearchInterval).Returns(interval);
            config.SetupGet(c => c.GrabBudgetEnabled).Returns(enabled);

            var localization = new Mock<ILocalizationService>();
            localization.Setup(l => l.GetLocalizedString("health.missingSearch.budgetDisabled")).Returns("Scheduled missing search requires the grab budget.");

            var result = new MissingSearchDisabledByBudgetCheck(config.Object, localization.Object).Check();

            Assert.That(result.Type, Is.EqualTo(expected));
            if (expected == HealthCheckResult.Warning)
            {
                Assert.That(result.Message, Is.EqualTo("Scheduled missing search requires the grab budget."));
            }
        }

        [Test]
        public void status_switch_publishes_config_saved_for_the_health_check()
        {
            var budget = new Mock<IGrabBudgetService>();
            var events = new Mock<IEventAggregator>();
            var controller = new GrabBudgetStatusController(budget.Object, Mock.Of<IConfigService>(), events.Object);

            controller.SetStatus(new GrabBudgetStatusUpdateResource { Enabled = false });

            budget.Verify(b => b.SetEnabled(false), Times.Once);
            events.Verify(e => e.PublishEvent(It.IsAny<ConfigSavedEvent>()), Times.Once);
        }
    }
}
