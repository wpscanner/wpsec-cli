#!/usr/bin/env python3
# -*- coding: utf-8 -*-
##
# WPSec command-line client
##
# License: MIT
##

import argparse
import json
import logging
import sys
import time
import html
import re
from dataclasses import dataclass
from enum import Enum
from typing import Dict, List, Optional, Any, Tuple
from urllib.parse import urlparse

import requests
from requests.adapters import HTTPAdapter
from requests.packages.urllib3.util.retry import Retry

try:
    from colorama import init, Fore, Back, Style
    init(autoreset=True)  # Initialize colorama
    COLORAMA_AVAILABLE = True
except ImportError:
    # Fallback if colorama is not installed
    COLORAMA_AVAILABLE = False
    class Fore:
        RED = GREEN = YELLOW = BLUE = MAGENTA = CYAN = WHITE = RESET = ''
    class Back:
        RED = GREEN = YELLOW = BLUE = MAGENTA = CYAN = WHITE = RESET = ''
    class Style:
        BRIGHT = DIM = NORMAL = RESET_ALL = ''


# Configuration
@dataclass
class Config:
    """Application configuration"""
    CLI_VERSION: str = "0.8.0"
    NAME: str = "WPSec"
    CLI_NAME: str = "WPSec CLI"
    API_VERSION: str = "v1"
    API_BASE_URL: str = "https://api.wpsec.com"
    API_TIMEOUT: int = 30
    MAX_RETRIES: int = 3
    RETRY_BACKOFF: float = 0.3
    SUPPORT_URL: str = "support@wpsec.com"


class ErrorMessages(Enum):
    """Centralized error messages with emojis"""
    API_DOWN = f"❌ Error: {Config.NAME} API is down. Please create a new support ticket at: {Config.SUPPORT_URL}"
    AUTH_FAILED = "🔐 Error: Client authentication failed, invalid client ID or client secret."
    INVALID_JSON = "📄 Error: Response is not valid JSON"
    NO_ACCESS_TOKEN = "🔑 Error: No access_token in response"
    API_TIMEOUT = f"⏱️  Error: {Config.NAME} API timeout. Please try again later."
    INVALID_URL = "🌐 Error: Invalid URL format"
    REPORT_NOT_FOUND = "🔍 Error: Report not found"
    NO_REPORTS = "📊 Error: No reports found on page {}"
    SITE_EXISTS = "⚠️  Error: Site already exists on your account"
    HTTP_ERROR = "🚨 Error: HTTP {code} - {message}"
    UNEXPECTED_STATUS = "⚠️  Warning: Unexpected status code {code} for {url}"
    PREMIUM_REQUIRED = "🔐 Error: Changing the scan schedule is a Premium feature. Upgrade at https://wpsec.com"
    PLAN_LIMIT = "🔐 Error: Your plan does not cover another site. Upgrade at https://wpsec.com"


# Emojis for different actions
class Emojis:
    SUCCESS = "✅"
    ERROR = "❌"
    WARNING = "⚠️"
    INFO = "ℹ️"
    SEARCH = "🔍"
    REPORT = "📊"
    SITE = "🌐"
    LOCK = "🔐"
    KEY = "🔑"
    CLOCK = "⏱️"
    ROCKET = "🚀"
    PING = "🏓"
    LIST = "📋"
    ADD = "➕"
    TRASH = "🗑️"
    SPARKLE = "✨"
    CALENDAR = "📅"
    ACCOUNT = "👤"
    PAUSE = "⏸️"


# Scan cadences accepted by the API. Validated client-side so a typo fails fast
# instead of costing a round trip.
SCHEDULES = ("daily", "weekly", "monthly")

# Report statuses the report-list endpoints can filter on. Sites and report rows
# may also carry "unknown", which is not a filter value.
REPORT_STATUSES = ("pending", "secure", "vulnerable", "error", "incomplete", "needs_review")

# Report-list page size bounds (per_page) enforced by the API.
PER_PAGE_MAX = 100

# Public report ids are alphanumeric. The length has changed over time (older ids
# are 32 hex characters, newer ones shorter), so only the character set and a sane
# length are checked here; the API decides whether the id exists.
REPORT_ID_RE = re.compile(r'^[A-Za-z0-9]{8,64}$')

# Returned by WPSecClient.report_page when a response carries no next_cursor field.
NO_CURSOR = object()

# Colour per scan status, for tables.
STATUS_COLORS = {
    'secure': Fore.GREEN,
    'vulnerable': Fore.RED,
    'error': Fore.YELLOW,
    'incomplete': Fore.YELLOW,
    'needs_review': Fore.MAGENTA,
    'pending': Fore.CYAN,
}


# ASCII art banner with color
BANNER = f"""{Fore.CYAN}__ __ ___ __ ___ ___ __
\\ V  V / '_ (_-</ -_) _|
 \\_/\\_/| .__/__/\\___\\__|
       |_|{Style.RESET_ALL}"""


class WPSecAPIError(Exception):
    """Custom exception for WPSec API errors"""
    pass


class WPSecClient:
    """WPSec API client with improved error handling and session management"""
    
    def __init__(self, config: Config):
        self.config = config
        self.session = self._create_session()
        self.token: Optional[str] = None
        self._setup_logging()
    
    def _setup_logging(self):
        """Configure logging"""
        logging.basicConfig(
            level=logging.WARNING,
            format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
        )
        self.logger = logging.getLogger(__name__)
    
    def _create_session(self) -> requests.Session:
        """Create a requests session with retry logic"""
        session = requests.Session()
        retry_strategy = Retry(
            total=self.config.MAX_RETRIES,
            backoff_factor=self.config.RETRY_BACKOFF,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["HEAD", "GET", "POST", "PUT", "DELETE", "OPTIONS", "TRACE"]
        )
        adapter = HTTPAdapter(max_retries=retry_strategy)
        session.mount("http://", adapter)
        session.mount("https://", adapter)
        session.headers.update({"User-Agent": f"{self.config.CLI_NAME}/{self.config.CLI_VERSION}"})
        return session
    
    def _check_response_status(self, response: requests.Response, expected_codes: List[int] = None) -> None:
        """Check HTTP response status code"""
        if expected_codes is None:
            expected_codes = [200, 201, 204]
        
        # Check content type for successful responses
        if response.status_code in expected_codes:
            content_type = response.headers.get('Content-Type', '').lower()
            # For API endpoints, we expect JSON responses
            if response.status_code == 200 and response.request.url.startswith(self.config.API_BASE_URL):
                if 'application/json' not in content_type and response.request.url != f"{self.config.API_BASE_URL}/{self.config.API_VERSION}/ping":
                    self.logger.warning(f"Unexpected content type '{content_type}' for API endpoint {response.request.url}")
            return
        
        # Handle specific error codes
        if response.status_code == 401:
            raise WPSecAPIError(ErrorMessages.AUTH_FAILED.value)
        elif response.status_code == 404:
            raise WPSecAPIError(ErrorMessages.REPORT_NOT_FOUND.value)
        elif response.status_code == 429:
            raise WPSecAPIError(f"{Emojis.WARNING} Rate limit exceeded. Please try again later.")
        elif response.status_code >= 500:
            raise WPSecAPIError(f"{Emojis.ERROR} Server error ({response.status_code}). Please try again later.")
        else:
            # Log unexpected status codes
            self.logger.warning(ErrorMessages.UNEXPECTED_STATUS.value.format(
                code=response.status_code, url=response.url
            ))
            # Try to get error message from response
            try:
                error_data = response.json()
                error_msg = error_data.get('message', response.text)
            except:
                error_msg = response.text or response.reason
            
            raise WPSecAPIError(ErrorMessages.HTTP_ERROR.value.format(
                code=response.status_code, message=error_msg
            ))
    
    def _make_request(self, method: str, url: str, expected_codes: List[int] = None, **kwargs) -> requests.Response:
        """Make HTTP request with error handling"""
        kwargs.setdefault('timeout', self.config.API_TIMEOUT)
        
        if self.token and 'headers' in kwargs:
            kwargs['headers']['Authorization'] = f"Bearer {self.token}"
        elif self.token:
            kwargs['headers'] = {'Authorization': f"Bearer {self.token}"}
        
        try:
            response = self.session.request(method, url, **kwargs)
            
            # Log response details for debugging
            self.logger.debug(f"{method} {url} - Status: {response.status_code}")
            self.logger.debug(f"Response headers: {response.headers}")
            
            # Check for empty response which might indicate an issue
            if response.status_code == 200 and not response.content:
                self.logger.warning(f"Empty 200 response from {url}")
            
            self._check_response_status(response, expected_codes)
            return response
        except requests.exceptions.ConnectionError:
            self.logger.error(f"Connection error: {url}")
            raise WPSecAPIError(ErrorMessages.API_DOWN.value)
        except requests.exceptions.Timeout:
            self.logger.error(f"Request timeout: {url}")
            raise WPSecAPIError(ErrorMessages.API_TIMEOUT.value)
        except requests.exceptions.RequestException as e:
            self.logger.error(f"Request failed: {e}")
            raise WPSecAPIError(f"{Emojis.ERROR} Error: Request failed - {str(e)}")
    
    def authenticate(self, client_id: str, client_secret: str) -> None:
        """Authenticate and obtain access token"""
        url = f"{self.config.API_BASE_URL}/oauth/token"
        payload = {
            "client_id": client_id,
            "client_secret": client_secret,
            "grant_type": "client_credentials"
        }
        
        try:
            response = self._make_request("POST", url, data=payload, expected_codes=[200, 201])
        except WPSecAPIError:
            raise
        
        if b'Client authentication failed' in response.content:
            raise WPSecAPIError(ErrorMessages.AUTH_FAILED.value)
        
        try:
            data = response.json()
        except json.JSONDecodeError:
            raise WPSecAPIError(f"{ErrorMessages.INVALID_JSON.value}:\n{response.text}")
        
        if 'access_token' not in data:
            raise WPSecAPIError(f"{ErrorMessages.NO_ACCESS_TOKEN.value}:\n{data}")
        
        self.token = data['access_token']
    
    def ping(self) -> Dict[str, Any]:
        """Ping the API to check if it's up"""
        start_time = time.time()
        url = f"{self.config.API_BASE_URL}/{self.config.API_VERSION}/ping"
        
        try:
            response = self._make_request("GET", url)
            response_time = time.time() - start_time
            
            if b'Ping Pong' in response.content:
                return {
                    'status': 'up',
                    'response_time': response_time,
                    'slow': response_time > 1
                }
            else:
                return {'status': 'down', 'response_time': response_time}
        except WPSecAPIError:
            return {'status': 'error', 'response_time': time.time() - start_time}
    
    def _url(self, path: str) -> str:
        """Absolute URL of an API path such as 'sites/12'"""
        return f"{self.config.API_BASE_URL}/{self.config.API_VERSION}/{path}"

    @staticmethod
    def _site_id(site_id: Any) -> str:
        """Validate a site id from the command line; site ids are numeric"""
        site_id = str(site_id).strip()
        if not site_id.isdigit():
            raise WPSecAPIError(
                f"{Emojis.WARNING} Invalid site ID: '{site_id}'\n"
                f"{Emojis.INFO} Site IDs are numeric (see 'get_sites')."
            )
        return site_id

    @staticmethod
    def _site_not_found(site_id: str, detail: str = "") -> WPSecAPIError:
        return WPSecAPIError(
            f"{Emojis.SEARCH} Site not found: {site_id}{detail}\n"
            f"{Emojis.INFO} Use 'get_sites' to list your site IDs."
        )

    @staticmethod
    def _json(response: requests.Response) -> Any:
        """Decode a JSON body, or fail with a readable error"""
        try:
            return response.json()
        except ValueError:
            raise WPSecAPIError(f"{ErrorMessages.INVALID_JSON.value}:\n{response.text[:500]}")

    def get_account(self) -> Dict[str, Any]:
        """Plan and site allowance of the account the token belongs to"""
        return self._json(self._make_request("GET", self._url("account")))

    def get_sites(self) -> List[Dict[str, Any]]:
        """Get a list of sites from the API"""
        return self._json(self._make_request("GET", self._url("sites")))

    def get_site(self, site_id: str) -> Dict[str, Any]:
        """Get one site, including the id of its newest report"""
        site_id = self._site_id(site_id)
        response = self._make_request("GET", self._url(f"sites/{site_id}"), expected_codes=[200, 404])
        if response.status_code == 404:
            raise self._site_not_found(site_id)
        return self._json(response)

    @staticmethod
    def _api_message(response: requests.Response) -> Optional[str]:
        """The human-readable message in an API error body, if it has one"""
        try:
            data = response.json()
        except ValueError:
            return None
        if not isinstance(data, dict):
            return None
        for key in ("errors", "message"):
            value = data.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        return None

    def add_site(self, title: str, url: str) -> Dict[str, Any]:
        """Add a site to the account"""
        # Validate and clean inputs
        url = url.strip()
        title = title.strip()
        
        # Validate title
        if not title:
            raise WPSecAPIError(
                f"{Emojis.WARNING} Site title cannot be empty\n"
                f"{Emojis.INFO} Please provide a descriptive title for the site"
            )
        
        if len(title) > 255:  # Reasonable limit
            raise WPSecAPIError(
                f"{Emojis.WARNING} Site title is too long (max 255 characters)\n"
                f"{Emojis.INFO} Current length: {len(title)} characters"
            )
        
        # Convert HTML entities in title
        title = html.escape(title)
        
        # Validate URL
        if not url:
            raise WPSecAPIError(
                f"{Emojis.WARNING} Site URL cannot be empty\n"
                f"{Emojis.INFO} Please provide a valid URL starting with http:// or https://"
            )
        
        if not self._is_valid_url(url):
            raise WPSecAPIError(f"{ErrorMessages.INVALID_URL.value}: {url}")
        
        # Additional URL validation
        parsed_url = urlparse(url)
        
        # Check for empty path and add trailing slash if needed
        if not parsed_url.path:
            url = url + '/'
        
        # Check for common URL issues
        if not parsed_url.netloc or parsed_url.netloc == '':
            raise WPSecAPIError(
                f"{Emojis.WARNING} Invalid URL: Missing domain name\n"
                f"{Emojis.INFO} Example: https://example.com"
            )
        
        # Check for spaces in URL
        if ' ' in url:
            raise WPSecAPIError(
                f"{Emojis.WARNING} Invalid URL: Contains spaces\n"
                f"{Emojis.INFO} URLs cannot contain spaces"
            )
        
        # Check for common typos
        if parsed_url.scheme == 'htpp' or parsed_url.scheme == 'htpps':
            raise WPSecAPIError(
                f"{Emojis.WARNING} Invalid URL scheme: '{parsed_url.scheme}'\n"
                f"{Emojis.INFO} Did you mean 'http' or 'https'?"
            )
        
        # Warn about localhost/private IPs (but allow them)
        if parsed_url.netloc in ['localhost', '127.0.0.1', '0.0.0.0']:
            self.logger.warning(f"Adding site with local URL: {url}")
        
        # Check for port in URL
        if ':' in parsed_url.netloc and not parsed_url.netloc.endswith(':80') and not parsed_url.netloc.endswith(':443'):
            # Extract port
            try:
                host, port = parsed_url.netloc.rsplit(':', 1)
                port_num = int(port)
                if port_num < 1 or port_num > 65535:
                    raise ValueError("Invalid port number")
            except ValueError:
                raise WPSecAPIError(
                    f"{Emojis.WARNING} Invalid port in URL: {parsed_url.netloc}\n"
                    f"{Emojis.INFO} Port must be between 1 and 65535"
                )
        
        api_url = f"{self.config.API_BASE_URL}/{self.config.API_VERSION}/sites"
        payload = {"title": title, "url": url}

        # 422 = validation failure (e.g. duplicate URL); allow it through
        # so we can surface a friendly message instead of a raw HTTP error.
        # 403 = the account's plan does not cover another site (the free plan
        # covers one site). The server's message says what applies, so show it.
        response = self._make_request("POST", api_url, data=payload, expected_codes=[200, 201, 403, 422])

        if response.status_code == 403:
            message = self._api_message(response)
            raise WPSecAPIError(f"{Emojis.LOCK} Error: {message}" if message else ErrorMessages.PLAN_LIMIT.value)

        if b'been taken' in response.content or b'already exists' in response.content \
                or b'already actively monitored' in response.content:
            raise WPSecAPIError(f"{ErrorMessages.SITE_EXISTS.value}: {title} ({url})")

        # 201 means added, or restored when the URL belonged to a site removed earlier.
        if response.status_code == 201 or b'"Site added"' in response.content:
            restored = b'restored' in response.content.lower()
            return {'status': 'restored' if restored else 'added', 'title': title, 'url': url}

        if b'Error' in response.content or response.status_code == 422:
            raise WPSecAPIError(f"{Emojis.ERROR} Error in response: {response.content.decode('utf-8')}")

        # Unknown response
        raise WPSecAPIError(f"{Emojis.WARNING} Unknown response from server: {response.content.decode('utf-8')}")

    def delete_site(self, site_id: str) -> Dict[str, Any]:
        """Remove a site from the account (soft delete on the server side)"""
        site_id = self._site_id(site_id)
        response = self._make_request("DELETE", self._url(f"sites/{site_id}"), expected_codes=[200, 202, 204, 404])

        if response.status_code == 404:
            raise self._site_not_found(site_id)

        return {'status': 'removed', 'id': site_id}

    def set_schedule(self, site_id: str, schedule: str) -> Dict[str, Any]:
        """Change how often a site is scanned. Premium accounts only."""
        site_id = self._site_id(site_id)

        schedule = schedule.strip().lower()
        if schedule not in SCHEDULES:
            raise WPSecAPIError(
                f"{Emojis.WARNING} Invalid schedule: '{schedule}'\n"
                f"{Emojis.INFO} Choose one of: {', '.join(SCHEDULES)}"
            )

        url = f"{self.config.API_BASE_URL}/{self.config.API_VERSION}/sites/{site_id}/schedule"
        # 403 (not Premium), 404 (not the caller's site) and 422 (bad value) are
        # expected outcomes we translate into friendly messages below.
        response = self._make_request(
            "PUT", url, data={"schedule": schedule}, expected_codes=[200, 403, 404, 422]
        )

        if response.status_code == 403:
            raise WPSecAPIError(ErrorMessages.PREMIUM_REQUIRED.value)

        if response.status_code == 404:
            raise self._site_not_found(site_id)

        if response.status_code == 422:
            raise WPSecAPIError(f"{Emojis.ERROR} {self._api_message(response) or response.text}")

        try:
            data = response.json()
        except json.JSONDecodeError:
            raise WPSecAPIError(f"{ErrorMessages.INVALID_JSON.value}:\n{response.text}")

        return {
            'status': 'updated',
            'id': data.get('id', site_id),
            'schedule': data.get('schedule', schedule),
        }

    def list_reports(self, page: Optional[int] = None, per_page: Optional[int] = None,
                     site_id: Optional[str] = None, status: Optional[str] = None,
                     since: Optional[str] = None, order: Optional[str] = 'desc',
                     cursor: Optional[int] = None) -> Dict[str, Any]:
        """One page of scan reports.

        With site_id this uses GET /v1/sites/{id}/reports, which answers 404 for a
        site that is not on the account, instead of an empty list. cursor switches to
        cursor paging (newest first, no total count); the API ignores order then.
        """
        params: Dict[str, Any] = {}
        if cursor is not None:
            params['cursor'] = cursor
        else:
            if page is not None:
                params['page'] = page
            if order:
                params['order'] = order
        if per_page is not None:
            params['per_page'] = per_page
        if status:
            params['status'] = status
        if since:
            params['since'] = since

        if site_id is not None:
            site_id = self._site_id(site_id)
            path = f"sites/{site_id}/reports"
        else:
            path = "reports"

        response = self._make_request("GET", self._url(path), params=params, expected_codes=[200, 404, 422])
        if response.status_code == 404:
            raise self._site_not_found(site_id) if site_id is not None else WPSecAPIError(
                f"{Emojis.ERROR} The API has no report list at {response.url}")
        if response.status_code == 422:
            raise WPSecAPIError(
                f"{Emojis.WARNING} The API rejected the report filters: "
                f"{self._api_message(response) or response.text}"
            )
        return self._json(response)

    @staticmethod
    def report_page(payload: Any) -> Tuple[List[Dict[str, Any]], Dict[str, Any], Any]:
        """Rows, pagination info and next cursor of one report-list response.

        GET /v1/reports puts the rows under numeric keys inside "data", next to a
        "paginate" object; GET /v1/sites/{id}/reports returns "data" as a list with
        "paginate" beside it. Both shapes are accepted, and next_cursor is looked for
        at the top level and inside "paginate" and "data". The cursor comes back as
        NO_CURSOR when the response has no next_cursor key at all, so a caller can
        tell "last page" (None) from "this response does not do cursors".
        """
        if not isinstance(payload, dict):
            return [], {}, NO_CURSOR
        data = payload.get('data')
        paginate: Dict[str, Any] = {}
        if isinstance(data, list):
            rows = data
        elif isinstance(data, dict):
            rows = list(data.values())
            if isinstance(data.get('paginate'), dict):
                paginate = data['paginate']
        else:
            rows = []
        if not paginate and isinstance(payload.get('paginate'), dict):
            paginate = payload['paginate']

        next_cursor: Any = NO_CURSOR
        for holder in (payload, paginate, data):
            if isinstance(holder, dict) and 'next_cursor' in holder:
                next_cursor = holder['next_cursor']
                break

        rows = [r for r in rows if isinstance(r, dict) and 'reportId' in r]
        return rows, paginate, next_cursor

    def get_latest_report(self, site_id: str, include_body: bool = False) -> Dict[str, Any]:
        """Newest report of one site; with include_body the full report is under 'report'"""
        site_id = self._site_id(site_id)
        params = {'include': 'body'} if include_body else None
        response = self._make_request("GET", self._url(f"sites/{site_id}/reports/latest"),
                                      params=params, expected_codes=[200, 404])
        if response.status_code == 404:
            raise self._site_not_found(site_id, ", or it has no report yet")
        return self._json(response)

    def get_report(self, report_id: str) -> Dict[str, Any]:
        """Get a report from the API"""
        report_id = report_id.strip()
        if not REPORT_ID_RE.match(report_id):
            self.logger.warning(f"Report ID '{report_id}' doesn't look like a valid format")
            raise WPSecAPIError(
                f"{Emojis.WARNING} Invalid report ID format: '{report_id}'\n"
                f"{Emojis.INFO} Report IDs are letters and digits only (see 'list_reports')."
            )

        url = self._url(f"report/{report_id}")

        response = self._make_request("GET", url, expected_codes=[200, 404])
        if response.status_code == 404:
            raise WPSecAPIError(
                f"{Emojis.SEARCH} Report not found: {report_id}\n"
                f"{Emojis.INFO} Reports listed with 'summary only' have no full report to fetch."
            )

        # Check content type
        content_type = response.headers.get('Content-Type', '')
        if 'text/html' in content_type:
            # Try to extract meaningful error from HTML
            html_text = response.text.strip()
            
            # Common error patterns in HTML responses
            error_patterns = [
                (r'Error\s+(\d+):\s*([^<\n]+)', 'Error {0}: {1}'),  # "Error 1: Report not found"
                (r'<title>([^<]+)</title>', '{0}'),  # Title tag
                (r'<h1>([^<]+)</h1>', '{0}'),  # H1 tag
                (r'<p class="error">([^<]+)</p>', '{0}'),  # Error paragraph
            ]
            
            error_msg = None
            for pattern, format_str in error_patterns:
                match = re.search(pattern, html_text, re.IGNORECASE)
                if match:
                    error_msg = format_str.format(*match.groups())
                    break
            
            if not error_msg:
                # If no pattern matched, try to get first 100 chars of text content
                text_only = re.sub(r'<[^>]+>', ' ', html_text)  # Remove HTML tags
                text_only = ' '.join(text_only.split())  # Normalize whitespace
                error_msg = text_only[:100] + '...' if len(text_only) > 100 else text_only
            
            self.logger.error(f"Got HTML response: {html_text[:500]}")
            
            # Provide specific error based on the message
            if 'not found' in error_msg.lower():
                raise WPSecAPIError(
                    f"{Emojis.SEARCH} {error_msg}\n"
                    f"{Emojis.INFO} Please check the report ID is correct."
                )
            elif 'permission' in error_msg.lower() or 'access' in error_msg.lower():
                raise WPSecAPIError(
                    f"{Emojis.LOCK} {error_msg}\n"
                    f"{Emojis.INFO} You may not have permission to access this report."
                )
            else:
                raise WPSecAPIError(
                    f"{Emojis.ERROR} API returned HTML instead of JSON: {error_msg}"
                )
        
        # Check for empty response
        if not response.content:
            raise WPSecAPIError(f"{Emojis.ERROR} Empty response from server")
        
        if b'"No resource found' in response.content:
            raise WPSecAPIError(ErrorMessages.REPORT_NOT_FOUND.value)
        
        try:
            return response.json()
        except json.JSONDecodeError as e:
            # Log the actual response for debugging
            self.logger.error(f"JSON decode error: {e}")
            self.logger.error(f"Response content: {response.content[:200]}...")  # First 200 chars
            
            # Try to provide helpful error message
            content_preview = response.content[:100].decode('utf-8', errors='ignore')
            raise WPSecAPIError(
                f"{Emojis.ERROR} Error parsing JSON response. "
                f"Response started with: {repr(content_preview)}"
            )
    
    @staticmethod
    def _is_valid_url(url: str) -> bool:
        """Check if the URL is valid"""
        try:
            result = urlparse(url)
            # More comprehensive validation
            return all([
                result.scheme in ['http', 'https'],
                result.netloc,
                # Check for valid characters in domain
                not any(char in result.netloc for char in [' ', '<', '>', '"', '{', '}', '|', '\\', '^', '`']),
                # Basic domain format check
                '.' in result.netloc or result.netloc in ['localhost', '127.0.0.1', '0.0.0.0']
            ])
        except (ValueError, AttributeError):
            return False


class WPSecCLI:
    """Command-line interface for WPSec"""
    
    def __init__(self):
        self.config = Config()
        self.client = WPSecClient(self.config)
    
    def run(self):
        """Main CLI entry point"""
        parser = self._create_parser()
        args = parser.parse_args()
        
        # Handle command aliases
        action_aliases = {
            'p': 'ping',
            'gs': 'get_sites',
            'sites': 'get_sites',
            'as': 'add_site',
            'add': 'add_site',
            'ds': 'delete_site',
            'del': 'delete_site',
            'ss': 'set_schedule',
            'schedule': 'set_schedule',
            'lr': 'list_reports',
            'reports': 'list_reports',
            'gr': 'get_report',
            'report': 'get_report',
            'acc': 'account',
            'plan': 'account',
            'site': 'get_site',
            'latest': 'latest_report',
        }
        
        if args.action in action_aliases:
            args.action = action_aliases[args.action]
        
        # Always show banner unless in quiet mode
        self.quiet_mode = hasattr(args, 'quiet') and args.quiet
        if not self.quiet_mode:
            print(BANNER)
            print(f"{Fore.CYAN}Version {self.config.CLI_VERSION}{Style.RESET_ALL}\n")
        
        # Enable debug mode if requested
        if hasattr(args, 'debug') and args.debug:
            logging.getLogger().setLevel(logging.DEBUG)
            if not self.quiet_mode:
                print(f"{Fore.YELLOW}{Emojis.INFO} Debug mode enabled{Style.RESET_ALL}")
        
        # Handle stage flag
        if hasattr(args, 'stage') and args.stage:
            self.config.API_BASE_URL = "https://api-stage.wpsec.com"
            self.client.config.API_BASE_URL = "https://api-stage.wpsec.com"
            if not self.quiet_mode:
                print(f"{Fore.YELLOW}{Emojis.INFO} Using staging API: https://api-stage.wpsec.com{Style.RESET_ALL}")
        
        # Override API URL if provided (takes precedence over --stage)
        if hasattr(args, 'api_url') and args.api_url:
            self.config.API_BASE_URL = args.api_url
            self.client.config.API_BASE_URL = args.api_url
            if not self.quiet_mode:
                print(f"{Fore.YELLOW}{Emojis.INFO} Using API URL: {args.api_url}{Style.RESET_ALL}")
        
        if not args.action:
            parser.print_help()
            return
        
        try:
            # Authenticate if not pinging
            if args.action != "ping":
                if not self.quiet_mode:
                    print(f"{Fore.YELLOW}{Emojis.LOCK} Authenticating...{Style.RESET_ALL}")
                self.client.authenticate(args.client_id, args.client_secret)
                if not self.quiet_mode:
                    print(f"{Fore.GREEN}{Emojis.SUCCESS} Authentication successful!{Style.RESET_ALL}\n")
            
            # Execute action
            action_method = getattr(self, f"_action_{args.action}")
            action_method(args)
            
        except WPSecAPIError as e:
            print(f"{Fore.RED}{str(e)}{Style.RESET_ALL}", file=sys.stderr)
            if not (hasattr(args, 'debug') and args.debug) and not self.quiet_mode:
                print(f"{Fore.YELLOW}{Emojis.INFO} Run with --debug flag for more details{Style.RESET_ALL}")
            sys.exit(1)
        except KeyboardInterrupt:
            if not self.quiet_mode:
                print(f"\n{Fore.YELLOW}{Emojis.WARNING} Operation cancelled by user{Style.RESET_ALL}", file=sys.stderr)
            sys.exit(130)
        except Exception as e:
            print(f"{Fore.RED}{Emojis.ERROR} Unexpected error: {e}{Style.RESET_ALL}", file=sys.stderr)
            if hasattr(args, 'debug') and args.debug:
                import traceback
                print(f"{Fore.YELLOW}\nDebug traceback:{Style.RESET_ALL}")
                traceback.print_exc()
            sys.exit(1)
    
    def _create_parser(self) -> argparse.ArgumentParser:
        """Create argument parser"""
        # Options usable BOTH before the positionals and after the subcommand
        # (e.g. `--quiet ID SECRET get_sites` or `ID SECRET get_sites --quiet`).
        # SUPPRESS defaults stop a subparser from clobbering a value set earlier.
        common = argparse.ArgumentParser(add_help=False)
        common.add_argument('-d', '--debug', action='store_true',
                            default=argparse.SUPPRESS, help='Enable debug output')
        common.add_argument('--stage', action='store_true', default=argparse.SUPPRESS,
                            help='Use staging API (https://api-stage.wpsec.com)')
        common.add_argument('-u', '--api-url', default=argparse.SUPPRESS,
                            help='Override API base URL (default: https://api.wpsec.com)')
        common.add_argument('-q', '--quiet', action='store_true',
                            default=argparse.SUPPRESS, help='Quiet mode - minimal output')

        parser = argparse.ArgumentParser(
            description=f"{self.config.NAME} command-line client {Emojis.ROCKET}",
            formatter_class=argparse.RawDescriptionHelpFormatter,
            epilog=f"{Fore.CYAN}For more information, visit: https://wpsec.com{Style.RESET_ALL}",
            parents=[common]
        )
        
        parser.add_argument("client_id", help="Client ID")
        parser.add_argument("client_secret", help="Client Secret")
        parser.add_argument(
            '-v', '--version',
            action='version',
            version=f'{self.config.CLI_NAME} {self.config.CLI_VERSION} {Emojis.SPARKLE}'
        )
        
        subparsers = parser.add_subparsers(dest="action", help="Available actions")
        
        # Ping command
        subparsers.add_parser("ping", help=f"{Emojis.PING} Ping the API", aliases=['p'], parents=[common])

        # Account command
        subparsers.add_parser("account", help=f"{Emojis.ACCOUNT} Show your plan and site allowance",
                              aliases=['acc', 'plan'], parents=[common])

        # Get sites command
        subparsers.add_parser("get_sites", help=f"{Emojis.SITE} Get all sites", aliases=['gs', 'sites'], parents=[common])

        # Get site command
        get_site_parser = subparsers.add_parser("get_site", help=f"{Emojis.SEARCH} Show one site and its newest report",
                                                aliases=['site'], parents=[common])
        get_site_parser.add_argument("site_id", help="Site ID (numeric, from get_sites)")

        # Add site command
        add_site_parser = subparsers.add_parser("add_site", help=f"{Emojis.ADD} Add a new site", aliases=['as', 'add'], parents=[common])
        add_site_parser.add_argument("title", help="Site title")
        add_site_parser.add_argument("url", help="Site URL (must include http:// or https://)")

        # Delete site command
        delete_site_parser = subparsers.add_parser("delete_site", help=f"{Emojis.TRASH} Remove a site", aliases=['ds', 'del'], parents=[common])
        delete_site_parser.add_argument("site_id", help="Site ID (numeric, from get_sites)")

        # Set schedule command
        set_schedule_parser = subparsers.add_parser(
            "set_schedule",
            help=f"{Emojis.CALENDAR} Change how often a site is scanned (Premium)",
            aliases=['ss', 'schedule'],
            parents=[common]
        )
        set_schedule_parser.add_argument("site_id", help="Site ID (numeric, from get_sites)")
        set_schedule_parser.add_argument("schedule", choices=SCHEDULES, help="How often to scan the site")

        # List reports command
        list_reports_parser = subparsers.add_parser("list_reports", help=f"{Emojis.LIST} List reports, newest first",
                                                    aliases=['lr', 'reports'], parents=[common])
        list_reports_parser.add_argument(
            "-p", "--page", type=self._positive_int, default=1, help="Page number (default: 1)"
        )
        list_reports_parser.add_argument(
            "-n", "--per-page", type=self._per_page, default=None,
            help=f"Reports per page, 1-{PER_PAGE_MAX} (API default: 50)"
        )
        list_reports_parser.add_argument("-s", "--site", dest="site_id", metavar="SITE_ID",
                                         help="Only reports of this site (ID from get_sites)")
        list_reports_parser.add_argument("--status", choices=REPORT_STATUSES, help="Only reports with this status")
        list_reports_parser.add_argument("--since", metavar="DATE",
                                         help="Only reports created at or after this date or date-time, UTC "
                                              "(e.g. 2026-12-01)")
        list_reports_parser.add_argument("--oldest-first", action="store_true",
                                         help="Oldest report first instead of newest first")
        list_reports_parser.add_argument("-a", "--all", action="store_true",
                                         help="Fetch every page (cursor paging) instead of one page")

        # Get report command
        get_report_parser = subparsers.add_parser("get_report", help=f"{Emojis.REPORT} Get a specific report", aliases=['gr', 'report'], parents=[common])
        get_report_parser.add_argument("report_id", help="Report ID (from list_reports)")
        get_report_parser.add_argument('-o', '--output', help='Output to file instead of stdout')

        # Latest report command
        latest_parser = subparsers.add_parser("latest_report", help=f"{Emojis.REPORT} Show the newest report of a site",
                                              aliases=['latest'], parents=[common])
        latest_parser.add_argument("site_id", help="Site ID (numeric, from get_sites)")
        latest_parser.add_argument('-b', '--body', action='store_true',
                                   help='Include the full report and print it as JSON')
        latest_parser.add_argument('-o', '--output', help='With --body: write the JSON to this file instead of stdout')

        return parser

    @staticmethod
    def _positive_int(value: str) -> int:
        try:
            number = int(value)
        except ValueError:
            raise argparse.ArgumentTypeError(f"'{value}' is not a whole number")
        if number < 1:
            raise argparse.ArgumentTypeError("must be 1 or more")
        return number

    @classmethod
    def _per_page(cls, value: str) -> int:
        number = cls._positive_int(value)
        if number > PER_PAGE_MAX:
            raise argparse.ArgumentTypeError(f"must be {PER_PAGE_MAX} or less")
        return number
    
    def _action_ping(self, args):
        """Handle ping action"""
        if not self.quiet_mode:
            print(f"{Fore.CYAN}{Emojis.PING} Pinging {self.config.NAME} API...{Style.RESET_ALL}")
        result = self.client.ping()
        
        if result['status'] == 'up':
            if result['slow']:
                print(f"{Fore.YELLOW}{Emojis.WARNING} {self.config.NAME} API is up, but response time is slow: "
                      f"{result['response_time']:.2f} seconds!{Style.RESET_ALL}")
            else:
                if self.quiet_mode:
                    print(f"up ({result['response_time']:.2f}s)")
                else:
                    print(f"{Fore.GREEN}{Emojis.SUCCESS} {self.config.NAME} API is up and running \\o/. "
                          f"Response time: {result['response_time']:.2f} seconds{Style.RESET_ALL}")
        else:
            print(f"{Fore.RED}{ErrorMessages.API_DOWN.value}{Style.RESET_ALL}")
    
    def _action_account(self, args):
        """Handle account action"""
        if not self.quiet_mode:
            print(f"{Fore.CYAN}{Emojis.ACCOUNT} Fetching account...{Style.RESET_ALL}\n")
        account = self.client.get_account()
        sites = account.get('sites') or {}
        used = sites.get('used')
        limit = sites.get('limit')  # null: the plan has no fixed number of sites
        can_add = account.get('canAddSite')
        change_schedule = (account.get('features') or {}).get('changeSchedule')

        if self.quiet_mode:
            print("\t".join([
                str(account.get('plan', 'N/A')),
                str(used) if used is not None else 'N/A',
                str(limit) if limit is not None else 'none',
                self._flag(can_add),
                self._flag(change_schedule),
            ]))
            return

        used_text = str(used) if used is not None else '?'
        sites_text = f"{used_text} of {limit} used" if limit is not None else f"{used_text} used (no fixed limit)"
        can_add_text = self._yes_no(can_add)
        if can_add is False:
            can_add_text += " (upgrade at https://wpsec.com)"
        self._print_fields([
            ("Plan", str(account.get('plan', 'N/A'))),
            ("Sites", sites_text),
            ("Can add a site", can_add_text),
            ("Change schedule", self._yes_no(change_schedule)),
        ])

    def _action_get_sites(self, args):
        """Handle get_sites action"""
        if not self.quiet_mode:
            print(f"{Fore.CYAN}{Emojis.SEARCH} Fetching sites...{Style.RESET_ALL}\n")
        sites = self.client.get_sites()
        self._pretty_print_sites(sites)

    def _action_get_site(self, args):
        """Handle get_site action"""
        if not self.quiet_mode:
            print(f"{Fore.CYAN}{Emojis.SEARCH} Fetching site {args.site_id}...{Style.RESET_ALL}\n")
        site = self.client.get_site(args.site_id)
        fields = self._site_fields(site)
        latest = site.get('latestReportId')

        if self.quiet_mode:
            print("\t".join(fields + [str(latest) if latest else 'N/A']))
            return

        site_id, name, url, schedule, status, last_scan, _ = fields
        self._print_fields([
            ("ID", site_id),
            ("Title", name),
            ("URL", url),
            ("Schedule", schedule),
            ("Status", status, STATUS_COLORS.get(status, '')),
            ("Last scan", f"{last_scan} UTC" if site.get('lastScan') else "never"),
            ("Paused", self._yes_no(site.get('paused'))),
            ("Latest report", str(latest) if latest else "none yet"),
        ])
        if latest:
            print(f"\n{Fore.CYAN}{Emojis.INFO} Full report: get_report {latest}  "
                  f"(or: latest_report {site_id} --body){Style.RESET_ALL}")

    def _action_add_site(self, args):
        """Handle add_site action"""
        if not self.quiet_mode:
            print(f"{Fore.CYAN}{Emojis.ADD} Adding new site...{Style.RESET_ALL}")
        result = self.client.add_site(args.title, args.url)
        if self.quiet_mode:
            print(f"{result['title']} ({result['url']})")
        elif result['status'] == 'restored':
            print(f"{Fore.GREEN}{Emojis.SUCCESS} Site restored: {result['title']} ({result['url']}). "
                  f"It was removed earlier; its scan history is back.{Style.RESET_ALL}")
        else:
            print(f"{Fore.GREEN}{Emojis.SUCCESS} Site added: {result['title']} ({result['url']}){Style.RESET_ALL}")

    def _action_delete_site(self, args):
        """Handle delete_site action"""
        if not self.quiet_mode:
            print(f"{Fore.CYAN}{Emojis.TRASH} Removing site {args.site_id}...{Style.RESET_ALL}")
        result = self.client.delete_site(args.site_id)
        if self.quiet_mode:
            print(f"removed\t{result['id']}")
        else:
            print(f"{Fore.GREEN}{Emojis.SUCCESS} Site removed: ID {result['id']}{Style.RESET_ALL}")

    def _action_set_schedule(self, args):
        """Handle set_schedule action"""
        if not self.quiet_mode:
            print(f"{Fore.CYAN}{Emojis.CALENDAR} Setting schedule for site {args.site_id} to {args.schedule}...{Style.RESET_ALL}")
        result = self.client.set_schedule(args.site_id, args.schedule)
        if self.quiet_mode:
            print(f"{result['id']}\t{result['schedule']}")
        else:
            print(f"{Fore.GREEN}{Emojis.SUCCESS} Schedule updated: site {result['id']} is now scanned "
                  f"{result['schedule']}{Style.RESET_ALL}")

    def _action_list_reports(self, args):
        """Handle list_reports action"""
        if not self.quiet_mode:
            print(f"{Fore.CYAN}{Emojis.LIST} Fetching reports...{Style.RESET_ALL}\n")
        order = 'asc' if args.oldest_first else 'desc'
        filters = {
            'per_page': args.per_page,
            'site_id': args.site_id,
            'status': args.status,
            'since': args.since,
        }

        if args.all:
            rows = self._fetch_all_reports(filters)
            if args.oldest_first:
                rows.reverse()  # cursor paging is always newest first
            self._pretty_print_reports(rows, order)
            return

        payload = self.client.list_reports(page=args.page, order=order, **filters)
        rows, paginate, _ = self.client.report_page(payload)
        self._pretty_print_reports(rows, order, page=args.page, paginate=paginate)

    def _fetch_all_reports(self, filters: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Every report matching the filters, newest first, using cursor paging"""
        filters = dict(filters, per_page=filters.get('per_page') or PER_PAGE_MAX)
        rows: List[Dict[str, Any]] = []
        cursor: Any = 0
        seen = set()
        while True:
            payload = self.client.list_reports(cursor=cursor, **filters)
            page_rows, _, next_cursor = self.client.report_page(payload)
            rows.extend(page_rows)
            if next_cursor is NO_CURSOR:
                raise WPSecAPIError(
                    f"{Emojis.ERROR} The API answered without a next_cursor, so --all cannot page "
                    f"through the reports.\n{Emojis.INFO} Use -p/--page instead."
                )
            if next_cursor is None or not page_rows:
                return rows
            if next_cursor in seen:
                raise WPSecAPIError(f"{Emojis.ERROR} The API returned cursor {next_cursor} twice; stopping.")
            seen.add(next_cursor)
            cursor = next_cursor

    def _action_get_report(self, args):
        """Handle get_report action"""
        if not self.quiet_mode:
            print(f"{Fore.CYAN}{Emojis.REPORT} Fetching report {args.report_id}...{Style.RESET_ALL}\n")
        report = self.client.get_report(args.report_id)
        self._output_json(report, args.output, "Report")

    def _action_latest_report(self, args):
        """Handle latest_report action"""
        include_body = args.body or bool(args.output)  # a file only makes sense with the body
        if not self.quiet_mode:
            print(f"{Fore.CYAN}{Emojis.REPORT} Fetching the newest report of site {args.site_id}..."
                  f"{Style.RESET_ALL}\n")
        latest = self.client.get_latest_report(args.site_id, include_body=include_body)

        if include_body:
            if latest.get('report') is None:
                raise WPSecAPIError(
                    f"{Emojis.WARNING} The newest report of site {args.site_id} "
                    f"({latest.get('reportId', '?')}, {latest.get('createdAt', '?')} UTC, "
                    f"status {latest.get('status', '?')}) has no full report."
                )
            self._output_json(latest, args.output, "Report")
            return

        if self.quiet_mode:
            print("\t".join(self._report_fields(latest)))
            return

        status = str(latest.get('status', 'N/A'))
        has_body = latest.get('hasBody')
        self._print_fields([
            ("Report ID", str(latest.get('reportId', 'N/A'))),
            ("Created at", f"{latest.get('createdAt', 'N/A')} UTC"),
            ("Site ID", str(latest.get('siteId', 'N/A'))),
            ("URL", str(latest.get('url') or 'N/A')),
            ("Status", status, STATUS_COLORS.get(status, '')),
            ("Full report", self._yes_no(has_body)),
        ])
        if has_body:
            print(f"\n{Fore.CYAN}{Emojis.INFO} Full report: latest_report {args.site_id} --body  "
                  f"(or: get_report {latest.get('reportId')}){Style.RESET_ALL}")

    # --- output helpers -------------------------------------------------------

    @staticmethod
    def _flag(value: Any) -> str:
        """true/false for scripts; N/A when the API did not say"""
        if value is True:
            return 'true'
        if value is False:
            return 'false'
        return 'N/A'

    @staticmethod
    def _yes_no(value: Any) -> str:
        if value is True:
            return 'yes'
        if value is False:
            return 'no'
        return 'unknown'

    @staticmethod
    def _site_fields(site: Dict[str, Any]) -> List[str]:
        """id, name, url, schedule, status, lastScan, paused: the quiet-mode columns of a site"""
        name = html.unescape(str(site.get('name') or site.get('title') or 'N/A'))
        return [
            str(site.get('id', 'N/A')),
            name,
            str(site.get('url') or site.get('title') or 'N/A'),
            str(site.get('schedule') or 'N/A'),
            str(site.get('status') or 'N/A'),
            str(site.get('lastScan') or 'N/A'),
            WPSecCLI._flag(site.get('paused')),
        ]

    @staticmethod
    def _report_fields(report: Dict[str, Any]) -> List[str]:
        """reportId, createdAt, url, status, siteId, hasBody: the quiet-mode columns of a report"""
        return [
            str(report.get('reportId', 'N/A')),
            str(report.get('createdAt', 'N/A')),
            str(report.get('url') or 'N/A'),
            str(report.get('status') or 'N/A'),
            str(report.get('siteId', 'N/A')),
            WPSecCLI._flag(report.get('hasBody')),
        ]

    def _print_fields(self, fields: List[tuple]):
        """Label/value lines; a field is (label, value) or (label, value, colour)"""
        width = max(len(f[0]) for f in fields) + 2
        for field in fields:
            label, value = field[0], field[1]
            colour = field[2] if len(field) > 2 else ''
            value_text = f"{colour}{value}{Style.RESET_ALL}" if colour else value
            print(f"{Fore.CYAN}{label + ':':<{width}}{Style.RESET_ALL}{value_text}")

    def _print_table(self, headers: List[str], rows: List[List[Tuple[str, str]]]):
        """A table with alternate rows dimmed. Each cell is (text, colour); the last
        column is not padded, so long URLs do not push out trailing spaces."""
        widths = [max([len(h)] + [len(row[i][0]) for row in rows]) + 2 for i, h in enumerate(headers)]
        header = ''.join(f"{h:<{widths[i]}}" for i, h in enumerate(headers[:-1])) + headers[-1]
        print(f"{Fore.CYAN}{Style.BRIGHT}{header}{Style.RESET_ALL}")
        print(f"{Fore.BLUE}{'-' * (sum(widths[:-1]) + max(widths[-1], 40))}{Style.RESET_ALL}")
        for n, row in enumerate(rows):
            dim = Style.DIM if n % 2 else ''
            line = dim
            for i, (text, colour) in enumerate(row):
                cell = text if i == len(row) - 1 else f"{text:<{widths[i]}}"
                line += f"{colour}{cell}{Style.RESET_ALL}{dim}" if colour else cell
            print(f"{line}{Style.RESET_ALL}")

    def _output_json(self, data: Any, output: Optional[str], what: str):
        """Print data as JSON, or write it to the output file"""
        json_str = json.dumps(data, indent=4)

        if output:
            try:
                with open(output, 'w') as f:
                    f.write(json_str)
            except IOError as e:
                print(f"{Fore.RED}{Emojis.ERROR} Error writing to file: {e}{Style.RESET_ALL}", file=sys.stderr)
                sys.exit(1)
            if not self.quiet_mode:
                print(f"{Fore.GREEN}{Emojis.SUCCESS} {what} saved to: {output}{Style.RESET_ALL}")
            return

        if COLORAMA_AVAILABLE and not self.quiet_mode:
            # Simple JSON syntax highlighting
            json_str = json_str.replace(': true', f': {Fore.CYAN}true{Style.RESET_ALL}')
            json_str = json_str.replace(': false', f': {Fore.CYAN}false{Style.RESET_ALL}')
            json_str = json_str.replace(': null', f': {Fore.MAGENTA}null{Style.RESET_ALL}')
        print(json_str)

    def _pretty_print_sites(self, sites: List[Dict[str, Any]]):
        """Print a list of sites in a pretty way"""
        if not sites:
            if self.quiet_mode:
                return
            print(f"{Fore.YELLOW}{Emojis.WARNING} No sites found.{Style.RESET_ALL}")
            return

        # Quiet mode: fixed tab-separated columns, so scripts can cut by position
        if self.quiet_mode:
            for site in sites:
                print("\t".join(self._site_fields(site)))
            return

        # A column only appears if the API reported that field for some site.
        has_schedule = any(site.get('schedule') for site in sites)
        has_status = any(site.get('status') for site in sites)
        has_last_scan = any('lastScan' in site for site in sites)

        headers = ['ID', 'Title']
        headers += ['Schedule'] if has_schedule else []
        headers += ['Status'] if has_status else []
        headers += ['Last scan (UTC)'] if has_last_scan else []
        headers += ['URL']

        rows = []
        for site in sites:
            site_id, name, url, schedule, status, last_scan, _ = self._site_fields(site)
            row = [(site_id, ''), (name, '')]
            if has_schedule:
                row.append((schedule, ''))
            if has_status:
                row.append((status, STATUS_COLORS.get(status, '')))
            if has_last_scan:
                row.append((last_scan if site.get('lastScan') else 'never', ''))
            row.append((f"{url}  ({Emojis.PAUSE} paused)" if site.get('paused') else url, ''))
            rows.append(row)

        self._print_table(headers, rows)
        print(f"\n{Fore.GREEN}{Emojis.SUCCESS} Total sites: {len(sites)}{Style.RESET_ALL}")

    def _pretty_print_reports(self, report_list: List[Dict[str, Any]], order: str,
                              page: Optional[int] = None, paginate: Optional[Dict[str, Any]] = None):
        """Print report rows; page and paginate describe the page when one page was fetched"""
        paginate = paginate or {}
        last_page = paginate.get('last_page')

        if not report_list:
            if self.quiet_mode:
                return
            if page and isinstance(last_page, int) and last_page and page > last_page:
                print(f"{Fore.RED}{Emojis.ERROR} Error: Page {page} is out of range. "
                      f"Valid range is 1 to {last_page}{Style.RESET_ALL}")
            elif page:
                print(f"{Fore.YELLOW}{ErrorMessages.NO_REPORTS.value.format(page)}{Style.RESET_ALL}")
            else:
                print(f"{Fore.YELLOW}{Emojis.WARNING} No reports found.{Style.RESET_ALL}")
            return

        if self.quiet_mode:
            for report in report_list:
                print("\t".join(self._report_fields(report)))
            return

        direction = 'oldest first' if order == 'asc' else 'newest first'
        print(f"{Fore.GREEN}{Emojis.REPORT} Listing {len(report_list)} reports below ({direction}):{Style.RESET_ALL}\n")

        has_status = any(r.get('status') for r in report_list)
        headers = ['Report ID', 'Created at (UTC)'] + (['Status'] if has_status else []) + ['URL']
        rows = []
        summary_only = 0
        for report in report_list:
            report_id, created_at, url, status, _, _ = self._report_fields(report)
            row = [(report_id, ''), (created_at, '')]
            if has_status:
                row.append((status, STATUS_COLORS.get(status, '')))
            if report.get('hasBody') is False:
                summary_only += 1
                url += "  (summary only)"
            row.append((url, ''))
            rows.append(row)
        self._print_table(headers, rows)

        if summary_only:
            print(f"\n{Fore.YELLOW}{Emojis.INFO} {summary_only} report(s) marked 'summary only' have no full "
                  f"report; get_report answers 404 for them.{Style.RESET_ALL}")

        if page is None:
            print(f"\n{Fore.CYAN}{Emojis.INFO} {len(report_list)} reports in total{Style.RESET_ALL}")
            return

        if paginate:
            total_pages = last_page if last_page is not None else '?'
            total_reports = paginate.get('total', '?')
            print(f"\n{Fore.CYAN}{Emojis.INFO} Page {page} of {total_pages} "
                  f"({total_reports} reports total){Style.RESET_ALL}")
            if isinstance(last_page, int) and page < last_page:
                print(f"{Fore.YELLOW}{Emojis.INFO} Hint: -p {page + 1} for the next page, "
                      f"--all for every report{Style.RESET_ALL}")


def main():
    """Main entry point"""
    # Add debug mode via environment variable
    import os
    if os.environ.get('WPSEC_DEBUG'):
        logging.getLogger().setLevel(logging.DEBUG)
        print(f"{Emojis.INFO} Debug mode enabled")
    
    if not COLORAMA_AVAILABLE:
        print(f"{Emojis.WARNING} Install colorama for colored output: pip install colorama")
    
    cli = WPSecCLI()
    cli.run()


if __name__ == "__main__":
    main()