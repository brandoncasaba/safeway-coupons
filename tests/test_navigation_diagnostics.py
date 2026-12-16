import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from selenium.common.exceptions import TimeoutException
from selenium.webdriver import ChromeOptions, Remote
from selenium.webdriver.remote.remote_connection import RemoteConnection
from urllib3.exceptions import ReadTimeoutError

from safeway_coupons.errors import BrowserNavigationTimeout, Error
from safeway_coupons.session import LoginSession

from .utils import create_account


def test_stalled_webdriver_transport_is_not_an_authentication_failure(
    capsys: pytest.CaptureFixture[str],
) -> None:
    config = pytest.importorskip("selenium.webdriver.remote.client_config")
    navigation = Event()
    release = Event()
    commands: list[tuple[str, Any]] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            pass

        def respond(self, value: Any) -> None:
            body = json.dumps({"value": value}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self) -> None:  # noqa: N802
            payload = json.loads(
                self.rfile.read(int(self.headers["Content-Length"]))
            )
            commands.append((self.path, payload))
            if self.path == "/session":
                self.respond({"sessionId": "offline", "capabilities": {}})
            elif self.path == "/session/offline/url":
                navigation.set()
                release.wait(3)
            else:
                self.respond(None)

        def do_DELETE(self) -> None:  # noqa: N802
            commands.append((self.path, "delete"))
            self.respond(None)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            local = f"http://127.0.0.1:{server.server_port}"

            def new_driver(*args: Any, **kwargs: Any) -> Remote:
                executor = RemoteConnection(
                    client_config=config.ClientConfig(
                        remote_server_addr=local, timeout=0.2
                    )
                )
                return Remote(
                    command_executor=executor, options=ChromeOptions()
                )

            with (
                patch(
                    "safeway_coupons.chrome_driver.uc.Chrome",
                    side_effect=new_driver,
                ),
                patch(
                    "safeway_coupons.chrome_driver._wait_for_browser_exit",
                    return_value=True,
                ),
                pytest.raises(BrowserNavigationTimeout) as err,
            ):
                LoginSession(create_account(), False, None)
            assert navigation.is_set()
        finally:
            release.set()
            server.shutdown()
            thread.join(2)
    assert isinstance(err.value.__cause__, ReadTimeoutError)
    assert "initial sign-in page" in str(err.value)
    assert "WebDriver transport read timeout" in str(err.value)
    assert "127.0.0.1" not in str(err.value)
    assert ("/session/offline/timeouts", {"pageLoad": 45000}) in commands
    assert commands.count(("/session/offline", "delete")) == 2
    assert "initial sign-in page" in capsys.readouterr().out


def test_page_load_timeout_after_cookie_prompt_is_not_swallowed(
    mock_undetected_chromedriver: MagicMock, mock_web_driver_wait: MagicMock
) -> None:
    driver = mock_undetected_chromedriver
    mock_web_driver_wait.return_value = driver
    driver.get.side_effect = [None, TimeoutException("synthetic detail")]
    with pytest.raises(BrowserNavigationTimeout) as err:
        LoginSession(create_account(), False, None)
    assert "reload after cookie prompt" in str(err.value)
    assert "browser page-load timeout" in str(err.value)
    assert "synthetic detail" not in str(err.value)
    assert driver.get.call_count == 2
    driver.quit.assert_called_once()


def test_driver_startup_error_is_not_masked(
    mock_undetected_chromedriver: MagicMock,
) -> None:
    with (
        patch(
            "safeway_coupons.chrome_driver.uc.Chrome",
            side_effect=OSError("startup failure"),
        ),
        pytest.raises(Error, match="startup failure"),
    ):
        LoginSession(create_account(), False, None)
    mock_undetected_chromedriver.quit.assert_not_called()


def test_cleanup_error_does_not_mask_page_load_timeout(
    mock_undetected_chromedriver: MagicMock,
) -> None:
    driver = mock_undetected_chromedriver
    driver.get.side_effect = TimeoutException("synthetic detail")
    driver.quit.side_effect = OSError("cleanup failure")
    with pytest.raises(BrowserNavigationTimeout) as err:
        LoginSession(create_account(), False, None)
    assert isinstance(err.value.__cause__, TimeoutException)
    driver.quit.assert_called_once()
