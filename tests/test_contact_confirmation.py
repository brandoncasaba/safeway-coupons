import shutil
import subprocess
from unittest.mock import MagicMock, patch

import pytest
from selenium.common.exceptions import TimeoutException

from safeway_coupons.session import LoginSession


def test_selector_matches_only_contact_dialog_button() -> None:
    binary = shutil.which("xmllint")
    if not binary:
        pytest.skip("xmllint is not installed")
    fixture = """<html><body><div id="app">
        <button id="unrelated">This is correct</button>
        <div role="dialog"><h2>Hi Test, is your info still correct?</h2>
            <button id="confirm"><span>This is correct</span></button>
            <a href="/profile">Update information</a>
        </div></div></body></html>"""
    result = subprocess.run(
        [
            binary,
            "--xpath",
            LoginSession.CONTACT_CONFIRMATION_BUTTON + "/@id",
            "-",
        ],
        input=fixture,
        text=True,
        capture_output=True,
        check=True,
        timeout=4,
    )
    assert result.stdout.strip() == 'id="confirm"'


@pytest.mark.parametrize("submit_timed_out", [False, True])
@pytest.mark.parametrize("confirm_timed_out", [False, True])
def test_confirms_known_contact_prompt_after_sign_in_without_resubmitting(
    monkeypatch: pytest.MonkeyPatch,
    submit_timed_out: bool,
    confirm_timed_out: bool,
) -> None:
    monkeypatch.delenv("SAFEWAY_CONFIRM_CONTACT_INFO", raising=False)
    session = LoginSession.__new__(LoginSession)
    driver, submit, confirm = MagicMock(), MagicMock(), MagicMock()
    driver.current_url = "https://www.safeway.com/"
    confirm.text = "This is correct"
    if submit_timed_out:
        submit.click.side_effect = TimeoutException("renderer timeout fixture")
    if confirm_timed_out:
        confirm.click.side_effect = TimeoutException(
            "confirmation timeout fixture"
        )
    driver.find_elements.side_effect = lambda *args: (
        [] if confirm.click.called else [confirm]
    )
    with patch.object(session, "_verification_required", return_value=False):
        session._submit_sign_in(driver, submit)
    submit.click.assert_called_once()
    confirm.click.assert_called_once()


def test_reappearing_contact_prompt_is_not_clicked_twice() -> None:
    session = LoginSession.__new__(LoginSession)
    driver, confirm = MagicMock(), MagicMock()
    driver.current_url = "https://www.safeway.com/"
    confirm.text = "This is correct"
    driver.find_elements.return_value = [confirm]
    confirm.click.side_effect = lambda: setattr(
        driver.find_elements, "return_value", []
    )
    with patch.object(session, "_verification_required", return_value=False):
        assert session._handle_contact_confirmation(driver)
        driver.find_elements.return_value = [confirm]
        with pytest.raises(RuntimeError, match="reappeared"):
            session._handle_contact_confirmation(driver)
    confirm.click.assert_called_once()


def test_unrelated_renderer_timeout_is_not_swallowed() -> None:
    session = LoginSession.__new__(LoginSession)
    driver, submit = MagicMock(), MagicMock()
    driver.find_elements.return_value = []
    original = TimeoutException("renderer timeout fixture")
    submit.click.side_effect = original
    with pytest.raises(TimeoutException) as error:
        session._submit_sign_in(driver, submit)
    assert error.value is original
    submit.click.assert_called_once()


def test_contact_confirmation_does_not_click_during_verification() -> None:
    session = LoginSession.__new__(LoginSession)
    driver, confirm = MagicMock(), MagicMock()
    driver.current_url = "https://www.safeway.com/"
    confirm.text = "This is correct"
    driver.find_elements.return_value = [confirm]
    with (
        patch.object(session, "_verification_required", return_value=True),
        pytest.raises(RuntimeError, match="verification"),
    ):
        session._handle_contact_confirmation(driver)
    confirm.click.assert_not_called()


def test_confirmation_does_not_resume_after_redirect() -> None:
    session = LoginSession.__new__(LoginSession)
    driver, confirm = MagicMock(), MagicMock()
    driver.current_url = "https://www.safeway.com/"
    confirm.text = "This is correct"
    confirm.click.side_effect = lambda: setattr(
        driver, "current_url", "https://other.example/"
    )
    driver.find_elements.side_effect = lambda *args: (
        [] if confirm.click.called else [confirm]
    )
    with (
        patch.object(session, "_verification_required", return_value=False),
        pytest.raises(RuntimeError, match="left Safeway"),
    ):
        session._handle_contact_confirmation(driver)
    confirm.click.assert_called_once()
