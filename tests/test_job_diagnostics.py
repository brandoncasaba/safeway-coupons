import os
import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from selenium.common.exceptions import TimeoutException

from safeway_coupons.errors import BrowserNavigationTimeout
from safeway_coupons.safeway import SafewayCoupons
from safeway_coupons.session import LoginSession

from .utils import create_account


def test_initial_timeout_restarts_browser_once(
    capsys: pytest.CaptureFixture[str],
) -> None:
    first, second = MagicMock(), MagicMock()
    first.get.side_effect = TimeoutException("fixture detail")
    second.get.side_effect = TimeoutException("fixture detail")
    with (
        patch(
            "safeway_coupons.chrome_driver.chrome_version", return_value="1.0"
        ),
        patch(
            "safeway_coupons.chrome_driver.uc.Chrome",
            side_effect=[first, second],
        ),
        patch(
            "safeway_coupons.chrome_driver._wait_for_browser_exit",
            return_value=True,
        ),
        pytest.raises(BrowserNavigationTimeout),
    ):
        LoginSession(create_account(), False, None)
    first.get.assert_called_once()
    first.quit.assert_called_once()
    second.get.assert_called_once()
    second.quit.assert_called_once()
    text = capsys.readouterr().out
    assert "event=browser_retry" in text
    assert "attempt=1" in text and "attempt=2" in text
    assert "fixture detail" not in text


def test_zero_coupon_summary(capsys: pytest.CaptureFixture[str]) -> None:
    with (
        patch("safeway_coupons.safeway.SafewayClient") as factory,
        patch("safeway_coupons.safeway.email_clip_results"),
    ):
        factory.return_value.get_offers.return_value = []
        SafewayCoupons(send_email=False).clip_for_account(create_account())
        factory.return_value.clip.assert_not_called()
    output = capsys.readouterr().out
    assert "event=coupon_summary" in output
    assert "offered=0 eligible=0 clipped=0 remaining=0" in output


def test_retry_recovers_with_new_driver_and_no_sign_in_submit(
    mock_web_driver_wait: MagicMock,
) -> None:
    first, second = MagicMock(), MagicMock()
    first.get.side_effect = TimeoutException("first attempt timed out")
    mock_web_driver_wait.side_effect = TimeoutException("no cookie prompt")
    second.get_cookie.side_effect = [
        {"value": '{"accessToken":"fixture"}'},
        {"value": '{"info":{"J4U":{"storeId":"123"}}}'},
    ]

    def new_driver(*args: object, **kwargs: object) -> MagicMock:
        if first.get.called:
            first.quit.assert_called_once()
            return second
        return first

    with (
        patch(
            "safeway_coupons.chrome_driver.chrome_version", return_value="1.0"
        ),
        patch(
            "safeway_coupons.chrome_driver.uc.Chrome", side_effect=new_driver
        ),
        patch(
            "safeway_coupons.chrome_driver._wait_for_browser_exit",
            return_value=True,
        ),
        patch.object(LoginSession, "_session_ready", return_value=True),
        patch.object(
            LoginSession, "_verification_required", return_value=False
        ),
        patch.object(LoginSession, "_wait_for_username") as username,
    ):
        session = LoginSession(create_account(), False, None)
    assert session.store_id == "123"
    username.assert_not_called()
    second.get.assert_called_once()
    second.quit.assert_called_once()


def test_initial_timeout_does_not_retry_if_browser_has_not_exited() -> None:
    driver = MagicMock(browser_pid=12345)
    driver.get.side_effect = TimeoutException("fixture detail")
    with (
        patch(
            "safeway_coupons.chrome_driver.chrome_version", return_value="1.0"
        ),
        patch(
            "safeway_coupons.chrome_driver.uc.Chrome", return_value=driver
        ) as factory,
        patch("safeway_coupons.chrome_driver.os") as os_mock,
        pytest.raises(BrowserNavigationTimeout),
    ):
        os_mock.name = "unsupported"
        LoginSession(create_account(), False, None)
    factory.assert_called_once()


@pytest.mark.parametrize("update_ok", [True, False])
def test_scheduled_runner_logs_update_and_preserves_gating(
    tmp_path: Path, update_ok: bool
) -> None:
    apt = tmp_path / "apt"
    apt.write_text(
        '#!/bin/sh\ncase "$1" in\n'
        'update) exit "$TEST_UPDATE_RC";;\nupgrade) exit 0;;\nesac\n'
    )
    apt.chmod(0o755)
    cli = tmp_path / "test-cli"
    cli.write_text(
        '#!/bin/sh\nprintf "TEST_CLI run_id=%s\\n" "$SAFEWAY_RUN_ID"\n'
    )
    cli.chmod(0o755)
    entrypoint = Path(__file__).resolve().parents[1] / "docker" / "entrypoint"
    result = subprocess.run(
        ["sh", str(entrypoint), "--run-scheduled", str(cli)],
        capture_output=True,
        text=True,
        env={
            **os.environ,
            "PATH": f'{tmp_path}:{os.environ["PATH"]}',
            "TEST_UPDATE_RC": "0" if update_ok else "11",
        },
        timeout=5,
    )
    assert result.returncode == (0 if update_ok else 11)
    assert "event=packages_update_start" in result.stdout
    assert "event=packages_update_end" in result.stdout
    assert "event=scheduled_run_end" in result.stdout
    if update_ok:
        assert "event=packages_upgrade_end" in result.stdout
        assert "TEST_CLI run_id=" in result.stdout
        cron_id = result.stdout.split("run_id=", 1)[1].split()[0]
        assert f"TEST_CLI run_id={cron_id}" in result.stdout
    else:
        assert "event=packages_upgrade_start" not in result.stdout
        assert "TEST_CLI" not in result.stdout
