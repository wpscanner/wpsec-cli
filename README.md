![Python](https://img.shields.io/badge/python-3670A0?style=for-the-badge&logo=python&logoColor=ffdd54) ![Docker](https://img.shields.io/badge/docker-%230db7ed.svg?style=for-the-badge&logo=docker&logoColor=white)

# WPSec.com Command-Line Client

A powerful command-line interface for the WPSec WordPress security scanning service. Manage your sites, run security reports, and monitor your WordPress installations from the terminal. API Documentation can be found [here](https://api.wpsec.com/api/documentation), a Premium account is needed at WPSec.com.

```
__ __ ___ __ ___ ___ __
\ V  V / '_ (_-</ -_) _|
 \_/\_/| .__/__/\___\__|
       |_|
```

## ✨ Features

- 🚀 **Fast API Integration** - Direct connection to WPSec's security scanning API
- 🌐 **Site Management** - Add, list and remove WordPress sites for monitoring
- 📅 **Scan Scheduling** - Set how often a site is scanned: daily, weekly or monthly
- 📊 **Report Management** - List reports newest first, filter by site, status or date, and view full reports as JSON
- 👤 **Account Overview** - See your plan, how many sites it covers and whether you can add another
- 🏓 **Health Monitoring** - Ping API endpoints to check service status
- 🎨 **Colorized Output** - Beautiful terminal output with emojis and colors
- 🔄 **Retry Logic** - Robust error handling with automatic retries
- 🐛 **Debug Mode** - Detailed logging for troubleshooting
- 📁 **File Output** - Save reports to files for further analysis

## 📋 Requirements

- Python 3.6 or higher
- `requests` library
- `colorama` (optional, for colored output)

### Installation

```bash
# Clone the repository
git clone https://github.com/wpscanner/wpsec-cli.git
cd wpsec-cli

# Install dependencies
pip install -r requirements.txt
```

**Alternative: Download single file**
```bash
# Download just the Python script
wget https://raw.githubusercontent.com/wpscanner/wpsec-cli/main/wpsec-cli.py

# Install dependencies manually
pip install requests colorama
```

### Installation with Docker

You can also use the docker version of the command line tool:

```bash
docker pull docker.io/jonaslejon/wpsec-cli:latest
```

### Basic Usage

```bash
# Check API status
python wpsec-cli.py CLIENT_ID CLIENT_SECRET ping

# List all your sites
python wpsec-cli.py CLIENT_ID CLIENT_SECRET get_sites

# Add a new site
python wpsec-cli.py CLIENT_ID CLIENT_SECRET add_site "My WordPress Site" "https://example.com"

# Remove a site (by ID, from get_sites)
python wpsec-cli.py CLIENT_ID CLIENT_SECRET delete_site SITE_ID

# Change how often a site is scanned (daily, weekly or monthly)
python wpsec-cli.py CLIENT_ID CLIENT_SECRET set_schedule SITE_ID weekly

# Show your plan and site allowance
python wpsec-cli.py CLIENT_ID CLIENT_SECRET account

# Show one site, with its last scan and newest report
python wpsec-cli.py CLIENT_ID CLIENT_SECRET get_site SITE_ID

# List security reports (newest first)
python wpsec-cli.py CLIENT_ID CLIENT_SECRET list_reports

# Only the vulnerable reports of one site since 1 December
python wpsec-cli.py CLIENT_ID CLIENT_SECRET list_reports --site SITE_ID --status vulnerable --since 2026-12-01

# Get a specific report
python wpsec-cli.py CLIENT_ID CLIENT_SECRET get_report REPORT_ID

# Get the newest full report of a site
python wpsec-cli.py CLIENT_ID CLIENT_SECRET latest_report SITE_ID --body
```

### Usage with Docker

Read more here: https://hub.docker.com/r/jonaslejon/wpsec-cli

```bash
# Using docker
docker run --rm jonaslejon/wpsec-cli:latest CLIENT_ID CLIENT_SECRET ping

# Save a report to the current directory: mount it on /work, the container's working
# directory, and run as your own user so the file is yours
docker run --rm --user "$(id -u):$(id -g)" -v "$PWD:/work" \
  jonaslejon/wpsec-cli:latest CLIENT_ID CLIENT_SECRET get_report REPORT_ID -o report.json
```

The image is based on `python:3-alpine` and runs as a non-root user (uid 10001) with no
setuid or setgid files and no pip; the CLI code is read-only inside the container.

## 📋 Requirements

- Python 3.6 or higher
- `requests` library
- `colorama` (optional, for colored output)

Install dependencies:

```bash
pip install requests colorama
```

## 🔧 Command Reference

### Global Options

| Option | Short | Description |
|--------|-------|-------------|
| `--debug` | `-d` | Enable debug output |
| `--quiet` | `-q` | Minimal output mode |
| `--stage` | | Use staging API environment |
| `--api-url` | `-u` | Override API base URL |
| `--version` | `-v` | Show version information |

### Commands

#### `ping` (alias: `p`)
Check if the WPSec API is responding.

```bash
python wpsec-cli.py CLIENT_ID CLIENT_SECRET ping
```

#### `account` (aliases: `acc`, `plan`)
Show your plan, how many sites it covers and whether you can add another site.

```bash
python wpsec-cli.py CLIENT_ID CLIENT_SECRET account
```

```
Plan:            premium
Sites:           3 of 10 used
Can add a site:  yes
Change schedule: yes
```

A plan with no fixed number of sites shows `3 used (no fixed limit)`. With `--quiet`
it prints `plan`, `used`, `limit` (`none` when there is no fixed limit), `canAddSite`
and `changeSchedule`, separated by tabs.

#### `get_sites` (aliases: `gs`, `sites`)
List all WordPress sites in your account, with each site's scan schedule, the result
of its most recent scan and when that scan ran.

```bash
python wpsec-cli.py CLIENT_ID CLIENT_SECRET get_sites
```

```
ID     Title    Schedule  Status      Last scan (UTC)      URL
--------------------------------------------------------------------------------------
50423  ISOC-SE  weekly    secure      2026-12-20 04:11:09  https://isoc.se
91818  ScanME   daily     vulnerable  2026-12-19 22:01:00  https://scanme.wpsec.com
```

Paused sites are marked `(paused)` after the URL. With `--quiet`, each site prints as
`id`, `name`, `url`, `schedule`, `status`, `lastScan`, `paused` separated by tabs (the
first four columns are the same as before v0.8.0).

#### `get_site` (alias: `site`)
Show one site, including the ID of its newest report.

```bash
python wpsec-cli.py CLIENT_ID CLIENT_SECRET get_site SITE_ID
```

With `--quiet` it prints the `get_sites` columns followed by `latestReportId`.

#### `add_site` (aliases: `as`, `add`)
Add a new WordPress site for monitoring. Adding the URL of a site you removed earlier
restores that site, with its scan history.

```bash
python wpsec-cli.py CLIENT_ID CLIENT_SECRET add_site "Site Title" "https://example.com"
```

**Arguments:**
- `title` - Descriptive name for the site
- `url` - Full URL including http:// or https://

The free plan covers one site. If your plan does not cover another site, `add_site`
prints the reason (for example, that the free plan covers one site) and nothing is added.
Run `account` first to see whether you can add another site.

#### `delete_site` (aliases: `ds`, `del`)
Remove a WordPress site from your account. This is a soft delete on the server (the
site is hidden and stops being scanned; its scan history is preserved).

```bash
python wpsec-cli.py CLIENT_ID CLIENT_SECRET delete_site SITE_ID
```

**Arguments:**
- `site_id` - Numeric site ID (get it from `get_sites`)

#### `set_schedule` (aliases: `ss`, `schedule`)
Change how often a site is scanned. Requires a Premium account.

```bash
python wpsec-cli.py CLIENT_ID CLIENT_SECRET set_schedule SITE_ID weekly
```

**Arguments:**
- `site_id` - Numeric site ID (get it from `get_sites`)
- `schedule` - One of `daily`, `weekly` or `monthly`

Setting a site to the schedule it already has succeeds and changes nothing. Use
`get_sites` to see the current schedule of every site.

#### `list_reports` (aliases: `lr`, `reports`)
List security reports, newest first, one page at a time.

```bash
python wpsec-cli.py CLIENT_ID CLIENT_SECRET list_reports --page 1
python wpsec-cli.py CLIENT_ID CLIENT_SECRET list_reports --site 50423 --status vulnerable
python wpsec-cli.py CLIENT_ID CLIENT_SECRET --quiet list_reports --all --since 2026-12-01
```

**Options:**
- `--page`, `-p` - Page number (default: 1)
- `--per-page`, `-n` - Reports per page, 1-100 (default: 50)
- `--site`, `-s` - Only reports of this site (ID from `get_sites`)
- `--status` - Only reports with this status: `pending`, `secure`, `vulnerable`, `error`, `incomplete` or `needs_review`
- `--since` - Only reports created at or after this date or date-time, UTC (e.g. `2026-12-01`)
- `--oldest-first` - Oldest report first
- `--all`, `-a` - Fetch every matching report instead of one page

Some reports have only a summary and no full report; they are marked `(summary only)`
and `get_report` answers "not found" for them. With `--quiet`, each report prints as
`reportId`, `createdAt`, `url`, `status`, `siteId`, `hasBody` separated by tabs.

#### `get_report` (aliases: `gr`, `report`)
Retrieve a specific security report.

```bash
python wpsec-cli.py CLIENT_ID CLIENT_SECRET get_report REPORT_ID
```

**Options:**
- `--output`, `-o` - Save to file instead of stdout

**Arguments:**
- `report_id` - Report ID, from `list_reports`, `get_site` or `latest_report`

#### `latest_report` (alias: `latest`)
Show the newest report of a site.

```bash
python wpsec-cli.py CLIENT_ID CLIENT_SECRET latest_report SITE_ID
python wpsec-cli.py CLIENT_ID CLIENT_SECRET latest_report SITE_ID --body -o latest.json
```

**Options:**
- `--body`, `-b` - Include the full report and print the whole response as JSON
- `--output`, `-o` - Write the JSON to this file (implies `--body`)

Without `--body` it shows the report's ID, time, status and whether a full report
exists. If the newest report has no full report, `--body` exits with an error.

Replace CLIENT_ID, CLIENT_SECRET, and REPORT_ID with appropriate values.

## 🔐 Configuration

You need to provide the client_id and client_secret as command-line arguments. The Rest JSON API keys (CLIENT_ID and CLIENT_SECRET) can be fetched here: https://wpsec.com/account/api.php

You'll need API credentials from your WPSec account:

1. Log into your WPSec dashboard
2. Navigate to API settings: https://wpsec.com/account/api.php
3. Generate a new Client ID and Client Secret
4. Use these credentials with every command

### Environment Variables (Optional)

Set debug mode via environment variable:

```bash
export WPSEC_DEBUG=1
python wpsec.py CLIENT_ID CLIENT_SECRET ping
```

## 📊 Output Formats

### Standard Output
Beautiful formatted tables with colors and emojis:

```
✅ WPSec API is up and running \o/. Response time: 0.23 seconds

🌐 Listing 3 sites below:

ID    Title              URL
--    -----              ---
123   My WordPress Site  https://example.com
124   Blog Site          https://blog.example.com
125   Shop Site          https://shop.example.com

✅ Total sites: 3
```

### Quiet Mode
Tab-separated values for scripting:

```bash
python wpsec-cli.py CLIENT_ID CLIENT_SECRET get_sites --quiet
123	My WordPress Site	https://example.com	weekly	secure	2026-12-20 04:11:09	false
124	Blog Site	https://blog.example.com	daily	vulnerable	2026-12-19 22:01:00	false
125	Shop Site	https://shop.example.com	monthly	unknown	N/A	true
```

### JSON Output
Reports are output as formatted JSON:

```bash
python wpsec-cli.py CLIENT_ID CLIENT_SECRET get_report REPORT_ID --output report.json
```

## 🐳 Building Docker Image

Always build with `--pull --no-cache`: the image takes Alpine's security updates at build
time (`apk upgrade`), and a cached layer would keep the updates of an older build.

```bash
docker build --pull --no-cache -t jonaslejon/wpsec-cli:0.8.0 -t jonaslejon/wpsec-cli:latest .
```

Multi-architecture (amd64 + arm64) build and push with SBOM and provenance, as published to Docker Hub:

```bash
docker buildx build --pull --no-cache --platform linux/amd64,linux/arm64 \
  --sbom=true --provenance=mode=max \
  -t jonaslejon/wpsec-cli:0.8.0 -t jonaslejon/wpsec-cli:latest --push .
```

Scan the result before or after pushing:

```bash
trivy image --platform linux/amd64 jonaslejon/wpsec-cli:0.8.0
```

## 🛠️ Advanced Usage

### Using with Scripts

```bash
#!/bin/bash
CLIENT_ID="your_client_id"
CLIENT_SECRET="your_client_secret"

# Check if API is available
if python wpsec-cli.py $CLIENT_ID $CLIENT_SECRET ping --quiet | grep -q "up"; then
    echo "API is healthy, proceeding..."
    # Add your automation logic here
else
    echo "API is down, aborting"
    exit 1
fi
```

### Batch Operations

```bash
# Add multiple sites
sites=(
    "Site 1,https://site1.com"
    "Site 2,https://site2.com"
    "Site 3,https://site3.com"
)

for site in "${sites[@]}"; do
    IFS=',' read -r title url <<< "$site"
    python wpsec-cli.py CLIENT_ID CLIENT_SECRET add_site "$title" "$url"
done
```

### Using Staging Environment

```bash
# Test against staging API
python wpsec-cli.py CLIENT_ID CLIENT_SECRET --stage ping

# Or use custom API URL
python wpsec-cli.py CLIENT_ID CLIENT_SECRET --api-url "https://custom-api.example.com" ping
```

## 🐛 Troubleshooting

### Common Issues

**Authentication Failed**
```
🔐 Error: Client authentication failed, invalid client ID or client secret.
```
- Verify your credentials are correct
- Check if credentials have expired
- Ensure you're using the correct API environment

**Invalid URL Format**
```
🌐 Error: Invalid URL format: example.com
```
- URLs must include `http://` or `https://`
- Example: `https://example.com` not `example.com`

**API Timeout**
```
⏱️ Error: WPSec API timeout. Please try again later.
```
- Check your internet connection
- Try using `--debug` flag for more details
- Consider using staging environment for testing

### Debug Mode

Enable verbose logging:

```bash
python wpsec-cli.py CLIENT_ID CLIENT_SECRET --debug ping
```

This will show:
- HTTP request/response details
- Authentication tokens (partially masked)
- API response times
- Error stack traces

### Getting Help

- Check the debug output first: `--debug`
- Verify API status: `ping` command
- Contact support: support@wpsec.com

## 🔄 Error Handling

The CLI includes robust error handling with:

- **Automatic Retries** - Failed requests are retried with exponential backoff
- **Rate Limiting** - Handles 429 responses gracefully
- **Network Issues** - Detects connection problems and timeouts
- **Validation** - Input validation for URLs, IDs, and parameters
- **Helpful Messages** - Clear error descriptions with suggested fixes

## 📈 Performance

- **Session Reuse** - HTTP connections are reused for efficiency
- **Retry Strategy** - Smart retry logic for temporary failures
- **Timeout Handling** - Configurable timeouts prevent hanging
- **Response Validation** - Validates API responses for reliability

## 📝 Todo

- _Site removal landed in v0.6.0 (`delete_site`)._
- _Scan scheduling landed in v0.7.0 (`set_schedule`)._
- _Account, single-site and per-site report commands landed in v0.8.0 (`account`, `get_site`, `latest_report`)._

## 🤝 Contributing

1. Fork the repository
2. Create a feature branch: `git checkout -b feature-name`
3. Make your changes
4. Add tests if applicable
5. Submit a pull request

### Development Setup

```bash
git clone https://github.com/wpscanner/wpsec-cli.git
cd wpsec-cli

# Install development dependencies
pip install -r requirements.txt

# Run tests
python -m pytest tests/

# Run linting
flake8 wpsec-cli.py
```

## 📄 License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

## 🔗 Links

- [WPSec Website](https://wpsec.com)
- [API Documentation](https://api.wpsec.com/api/documentation)
- [Docker Hub](https://hub.docker.com/r/jonaslejon/wpsec-cli)
- [Support](mailto:support@wpsec.com)
- [GitHub Issues](https://github.com/wpscanner/wpsec-cli/issues)

## 📊 Version History

### v0.8.0 (Current)
- Added `account` command: plan, sites used and allowed, and whether you can add a site (aliases: `acc`, `plan`)
- Added `get_site` command: one site with its newest report ID (alias: `site`)
- Added `latest_report` command: the newest report of a site, with `--body` for the full report (alias: `latest`)
- `list_reports` is sorted newest first by the API, and gains `--site`, `--status`, `--since`, `--per-page`, `--oldest-first` and `--all`
- `list_reports` shows each report's status and marks reports that have no full report
- `get_sites` shows each site's last scan result, last scan time and whether it is paused
- `get_report` accepts the shorter report IDs the API now issues, and explains a "not found" for summary-only reports
- `add_site` reports a restored site (re-adding a removed URL) as restored instead of failing
- Global flags such as `--quiet` now work after `set_schedule`
- Docker image: based on `python:3-alpine` (was Debian slim) and takes Alpine security updates at build time; runs as uid 10001 with no setuid/setgid files and no pip; code is read-only and the working directory is `/work`. Trivy: 0 findings, against 270 (67 HIGH) in the 0.7.1 image

### v0.7.1
- `add_site` shows a clear message when your plan does not cover another site, instead of a raw HTTP 403 error

### v0.7.0
- Added `set_schedule` command to change a site's scan frequency (aliases: `ss`, `schedule`)
- `get_sites` now shows each site's schedule

### v0.6.0
- Added `delete_site` command to remove sites (aliases: `ds`, `del`)
- `get_sites` now shows the real site URL (API now returns it)
- Friendlier "site already exists" message on duplicate `add_site`

### v0.5.0
- Added colorized output with emojis
- Improved error handling and validation
- Added debug mode and quiet mode
- Enhanced report pagination
- Better URL validation
- Added file output for reports

---

Made with ❤️ by the WPSec team