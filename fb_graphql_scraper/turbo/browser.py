"""Read the profile and one fresh timeline request from the existing browser."""
from selenium.common.exceptions import (
    ElementClickInterceptedException, StaleElementReferenceException, TimeoutException,
)
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from seleniumwire.utils import decode

from ..profile_lookup import MissingProfileID, get_user_id, profile_id_from_html, profile_url
from ..utils.locator import PageLocators
from .transport import TimelineError, TimelineRequest, response_documents

_BOOTSTRAP_ATTEMPTS = 3


def open_profile(scraper, target, display_progress):
    if type(target) not in (str, int) or (isinstance(target, int) and target < 1):
        raise ValueError("Expected a public Facebook username or positive numeric ID")
    handle = str(target).strip().removeprefix("@")
    url = profile_url(handle)
    driver = scraper.page_optional.driver
    del driver.requests
    driver.get(url + "?locale=en_us")

    if handle.isascii() and handle.isdecimal():
        user_id = handle
    else:
        try:
            user_id = profile_id_from_html(handle, driver.current_url, driver.page_source)
        except MissingProfileID:
            user_id = get_user_id(handle)

    profile = scraper._collect_profile(handle, display_progress=display_progress)

    return handle, user_id, profile


def open_timeline(scraper, target, display_progress):
    _, user_id, profile = open_profile(scraper, target, display_progress)
    driver = scraper.page_optional.driver

    def current_request(_driver):
        for request in reversed(_driver.requests):
            capture = TimelineRequest.from_request(request, user_id, display_progress)
            if capture is None or request.response is None:
                continue
            response = request.response
            if not 200 <= response.status_code < 300:
                raise TimelineError(f"Browser timeline request returned HTTP {response.status_code}")
            body = decode(response.body, response.headers.get("Content-Encoding", "identity"))
            # A blocked browser request should not launch a pool of HTTP workers.
            saw_data = False
            for fragment in response_documents(body.decode("utf-8")):
                if isinstance(fragment.get("data"), dict):
                    saw_data = True
            if not saw_data:
                raise TimelineError("Browser timeline response did not contain data")
            return capture
        return False

    capture = current_request(driver)
    if capture:
        return capture, profile
    for attempt in range(_BOOTSTRAP_ATTEMPTS):
        if attempt:
            # Facebook sometimes serves a "This page isn't available" shell that never
            # issues the timeline query. A fresh load usually recovers; a bounded count
            # keeps a persistent failure visible.
            del driver.requests
            driver.refresh()
            capture = current_request(driver)
            if capture:
                return capture, profile
        buttons = driver.find_elements(By.CSS_SELECTOR, '[role="dialog"] [aria-label="Close"]')
        for button in buttons or driver.find_elements(*PageLocators.CLOSELOGIN):
            try:
                if button.is_displayed():
                    button.click()
                    break
            except (ElementClickInterceptedException, StaleElementReferenceException):
                continue
        for _ in range(3):
            scraper.page_optional.scroll_window_with_parameter("1800")
            try:
                return WebDriverWait(driver, 5).until(current_request), profile
            except TimeoutException:
                continue
    raise TimelineError("No matching public timeline request for this profile; "
                        "check that the public feed loads in the browser.")
