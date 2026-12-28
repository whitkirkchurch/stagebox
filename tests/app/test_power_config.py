"""Power reply deadlines must fit inside the expected-state assertion interval."""

import pytest

from stagebox.config import PowerDevice, SiteConfig


@pytest.mark.parametrize(
    "timing",
    [
        {"heartbeatMs": 1000},
        {"heartbeatMs": 5000, "replyTimeoutMs": 5001},
        {"heartbeatMs": 30_000, "replyTimeoutMs": 30_001},
    ],
)
def test_site_rejects_reply_deadlines_longer_than_heartbeats(timing):
    with pytest.raises(ValueError, match="replyTimeoutMs must not exceed heartbeatMs"):
        SiteConfig.model_validate(
            {"powerDevices": [{"name": "lights", "label": "Lights", "topic": "power/lights", **timing}]}
        )


@pytest.mark.parametrize(
    "timing",
    [{}, {"heartbeatMs": 1000, "replyTimeoutMs": 1000}, {"heartbeatMs": 5000}, {"heartbeatMs": 5001}],
)
def test_default_and_boundary_reply_deadlines_remain_valid(timing):
    device = PowerDevice(name="lights", label="Lights", topic="power/lights", **timing)
    assert device.replyTimeoutMs <= device.heartbeatMs
