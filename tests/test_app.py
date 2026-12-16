import os
import sys
from pathlib import Path
from typing import Any, cast
from unittest import mock

import pytest
import pytest_mock

from safeway_coupons import app
from safeway_coupons.app import main
from safeway_coupons.errors import BrowserNavigationTimeout


def test_continue_on_error_reports_only_sanitized_navigation_timeout(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        sys, "argv", ["safeway-coupons", "--continue-on-error"]
    )
    monkeypatch.setenv("SAFEWAY_ACCOUNT_USERNAME", "fixture-user")
    monkeypatch.setenv("SAFEWAY_ACCOUNT_PASSWORD", "fixture")
    try:
        raise RuntimeError("raw challenge details fixture")
    except RuntimeError as cause:
        timeout = BrowserNavigationTimeout(
            cause,
            "reload after cookie prompt",
            "browser page-load timeout",
            45,
        )
        timeout.__cause__ = cause
    with mock.patch.object(app, "SafewayCoupons") as coupons:
        coupons.return_value.clip_for_account.side_effect = timeout
        with pytest.raises(SystemExit) as status:
            main()
    assert status.value.code == 1
    stderr = capsys.readouterr().err
    assert "reload after cookie prompt: browser page-load timeout" in stderr
    assert "raw challenge details fixture" not in stderr


def test_no_accounts(mocker: pytest_mock.MockerFixture) -> None:
    mocker.patch.object(sys, "argv", ["safeway-coupons"])
    mocker.patch.object(os, "environ", {})
    with pytest.raises(SystemExit):
        main()


@pytest.mark.parametrize(
    ["debug_level", "expected_exception"],
    [
        (0, SystemExit),
        (1, Exception),
        (2, Exception),
    ],
)
def test_app_error(
    mocker: pytest_mock.MockerFixture,
    debug_level: int,
    expected_exception: type[Exception],
) -> None:
    mocker.patch.object(app, "SafewayCoupons")
    mocker.patch.object(
        sys, "argv", ["safeway-coupons"] + (["-d"] * debug_level)
    )
    mocker.patch.object(
        os,
        "environ",
        {
            "SAFEWAY_ACCOUNT_USERNAME": "ness@onett.example",
            "SAFEWAY_ACCOUNT_PASSWORD": "pk_fire",
        },
    )
    cast(
        mock.MagicMock, app.SafewayCoupons
    ).return_value.clip_for_account.side_effect = Exception("Test error")
    with pytest.raises(expected_exception):
        main()


@pytest.mark.parametrize(
    ["argv", "expected_args"],
    [
        pytest.param(
            [],
            dict(
                send_email=True,
                no_email_on_zero=False,
                sendmail=["/usr/sbin/sendmail"],
                debug_level=0,
                debug_dir=Path("."),
                sleep_level=0,
                dry_run=False,
                max_clip_count=0,
                interactive_sign_in=False,
            ),
            id="Default values",
        ),
        pytest.param(
            ["-d", "-d", "-SS"],
            dict(
                send_email=True,
                no_email_on_zero=False,
                sendmail=["/usr/sbin/sendmail"],
                debug_level=2,
                debug_dir=Path("."),
                sleep_level=2,
                dry_run=False,
                max_clip_count=0,
                interactive_sign_in=False,
            ),
            id="Debug and sleep levels 2",
        ),
        pytest.param(
            ["--sendmail", "/my/special/sendmail"],
            dict(
                send_email=True,
                no_email_on_zero=False,
                sendmail=["/my/special/sendmail"],
                debug_level=0,
                debug_dir=Path("."),
                sleep_level=0,
                dry_run=False,
                max_clip_count=0,
                interactive_sign_in=False,
            ),
            id="Custom sendmail",
        ),
        pytest.param(
            [
                "--sendmail",
                (
                    "/my/special/sendmail "
                    '--do-the-thing "with an argument value with spaces"'
                ),
            ],
            dict(
                send_email=True,
                no_email_on_zero=False,
                sendmail=[
                    "/my/special/sendmail",
                    "--do-the-thing",
                    "with an argument value with spaces",
                ],
                debug_level=0,
                debug_dir=Path("."),
                sleep_level=0,
                dry_run=False,
                max_clip_count=0,
                interactive_sign_in=False,
            ),
            id="Custom sendmail with arguments",
        ),
        pytest.param(
            ["-n"],
            dict(
                send_email=False,
                no_email_on_zero=False,
                sendmail=["/usr/sbin/sendmail"],
                debug_level=0,
                debug_dir=Path("."),
                sleep_level=0,
                dry_run=False,
                max_clip_count=0,
                interactive_sign_in=False,
            ),
            id="No email",
        ),
        pytest.param(
            ["-z"],
            dict(
                send_email=True,
                no_email_on_zero=True,
                sendmail=["/usr/sbin/sendmail"],
                debug_level=0,
                debug_dir=Path("."),
                sleep_level=0,
                dry_run=False,
                max_clip_count=0,
                interactive_sign_in=False,
            ),
            id="No email on zero",
        ),
        pytest.param(
            ["-p", "--max-clip", "42"],
            dict(
                send_email=True,
                no_email_on_zero=False,
                sendmail=["/usr/sbin/sendmail"],
                debug_level=0,
                debug_dir=Path("."),
                sleep_level=0,
                dry_run=True,
                max_clip_count=42,
                interactive_sign_in=False,
            ),
            id="Dry run and max clip count",
        ),
    ],
)
def test_args(
    mocker: pytest_mock.MockerFixture,
    argv: list[str],
    expected_args: dict[str, Any],
) -> None:
    mocker.patch.object(app, "SafewayCoupons")
    mocker.patch.object(sys, "argv", ["safeway-coupons"] + argv)
    mocker.patch.object(
        os,
        "environ",
        {
            "SAFEWAY_ACCOUNT_USERNAME": "ness@onett.example",
            "SAFEWAY_ACCOUNT_PASSWORD": "pk_fire",
        },
    )
    main()
    cast(mock.MagicMock, app.SafewayCoupons).assert_called_once_with(
        **expected_args
    )


@pytest.mark.parametrize(
    ["env_value", "expected"],
    [
        ("1", True),
        ("true", True),
        ("YES", True),
        ("on", True),
        ("0", False),
        ("false", False),
        ("", False),
    ],
)
def test_no_email_on_zero_env(
    mocker: pytest_mock.MockerFixture,
    env_value: str,
    expected: bool,
) -> None:
    mocker.patch.object(app, "SafewayCoupons")
    mocker.patch.object(sys, "argv", ["safeway-coupons"])
    mocker.patch.object(
        os,
        "environ",
        {
            "SAFEWAY_ACCOUNT_USERNAME": "ness@onett.example",
            "SAFEWAY_ACCOUNT_PASSWORD": "pk_fire",
            "NO_EMAIL_ON_ZERO": env_value,
        },
    )
    main()
    _, kwargs = cast(mock.MagicMock, app.SafewayCoupons).call_args
    assert kwargs["no_email_on_zero"] is expected
