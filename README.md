# X Scraper

## Overview

**X Scraper** is a Python-based web scraping tool for collecting user profiles and recent posts from the [X platform](https://x.com), based on keywords or hashtags. It uses **Playwright** for automation, **SQLite** for data storage, and **Flask** for a web interface. Designed for human-like behavior and anti-detection, it ensures efficient, balanced data collection.

---

## Features

- **Profile Scraping**: Fetches user details like name, handle, bio, followers, and following.
- **Post Scraping**: Gathers recent posts (e.g., from the last 90 days) with text, images, likes, comments, and retweets.
- **Balanced Search**: Evenly distributes scraping across multiple keywords or hashtags.
- **Anti-Detection**: Random delays, human-like mouse movements, browser spoofing (WebGL, canvas).
- **SQLite Storage**: Saves all data to `local_data.db`.
- **Web UI**: Flask-based interface for configuration, monitoring, and CSV export.
- **Error Handling**: Handles CAPTCHAs, timeouts, and allows graceful shutdowns with `Ctrl+C`.

---

## Requirements

- **Python**: 3.8+
- **OS**: Windows, macOS, or Linux
- **Dependencies** (in `requirements.txt`):
  - `playwright`, `aiohttp`, `aiofiles`, `fake-useragent`, `python-dotenv`, `tqdm`, `ratelimit`, `json-log-formatter`, `flask`
- **Browser**: Install Chromium via `playwright install`

---

## Installation

### 1. Clone or Set Up Project Directory
Use the path:  
`C:\Users\pavilion14\OneDrive\Desktop\X.v3`  
Or your preferred directory.

### 2. Create & Activate Virtual Environment

```bash
python -m venv .venv

Windows:

bash
Copy
Edit
.venv\Scripts\activate
macOS/Linux:

bash
Copy
Edit
source .venv/bin/activate
3. Install Dependencies
bash
Copy
Edit
pip install -r requirements.txt
4. Install Playwright Browsers
bash
Copy
Edit
playwright install
5. Set Up Environment Variables
Create a .env file inside XScraperScript directory:

env
Copy
Edit
TWITTER_USERNAME=your_username  
TWITTER_PASSWORD=your_password
Usage
Start the Flask Server
bash
Copy
Edit
python app.py
Runs on:

http://127.0.0.1:5000

http://192.168.0.11:5000 (local network)

Web Interface
Open http://127.0.0.1:5000

Configure Inputs
Keywords: e.g., tesla

Hashtags: e.g., #btc

Set Scraping Settings
Max Profiles: 100

Min/Max Followers: 200, 15000000

Last Post Days: 90

Enable Post Scraping: true

Max Posts per Profile: 1

Click "Scrape" to start.

Monitor Progress
Console or scraper.log will show:

yaml
Copy
Edit
2025-07-23 22:21:09,727 - INFO - Collected 5 new links for 'btc'. Total unique links: 5
2025-07-23 22:22:12,268 - INFO - Successfully scraped and saved profile: @TheBTCTherapist. Total scraped: 1
Exporting & Querying Data
Export CSV
bash
Copy
Edit
curl http://127.0.0.1:5000/export_csv -o scrape_data.csv
Query SQLite
bash
Copy
Edit
sqlite3 local_data.db "SELECT * FROM profiles;"
sqlite3 local_data.db "SELECT * FROM posts;"
Configuration File (Optional)
Location:
C:\Users\pavilion14\OneDrive\Desktop\X.v3\config.json

Example:

json
Copy
Edit
{
  "search_terms": ["#Web3Devs", "#AIinCrypto"],
  "min_followers": 5000,
  "max_profiles": 50,
  "last_post_days": 90,
  "scrape_posts": true,
  "max_posts_per_profile": 2,
  "headless": false,
  "human_delays": {
    "post_page_load": { "min": 2, "max": 4 }
  }
}
Data Storage
Database: local_data.db

profiles: User details

posts: Post content

search_terms, scrape_settings: Metadata

Media: Images saved to media/ directory

Key Implementation Details
Anti-Detection
Fake user agents

WebGL & canvas spoofing

Cookie persistence (cookies.json)

Human-like delays

Rate Limiting
ratelimit restricts to 30 requests/min

Retries on timeouts with exponential backoff

Recency Check
Only first 2 posts are checked

Profiles with no recent posts are skipped

Balanced Profile Collection
Distributes max_profiles evenly

Cycles through keywords to maximize scraping

Troubleshooting
Fewer Profiles from a Term
Check scraper.log for:

pgsql
Copy
Edit
No 'UserCell' buttons found.
Check duplicates:

bash
Copy
Edit
sqlite3 local_data.db "SELECT handle, scraped_at FROM profiles;"
CAPTCHA Issues
Waits 5 minutes for manual resolution

Consider adding CAPTCHA-solving service

Slow Performance
Adjust HUMAN_DELAYS in config.json:

json
Copy
Edit
"post_page_load": { "min": 2, "max": 4 }
Wrong Post URLs
Check tweet_link_element selector in scraper.py

Script Crashes
Exit code -1: Check scraper.log and console

Verify .env credentials and playwright install

Limitations
CAPTCHA: No automatic solver

Rate Limits: May throttle requests

Dynamic UI: Some elements may not load

Single-Threaded: No parallel scraping yet

Contributing
Submit issues or feature requests via the project repo

Maintain anti-detection and logging practices

License
For educational and research purposes only. Ensure compliance with X's Terms of Service and applicable laws.

Contact
For support, email the maintainer (Rajab C. Bett) or open an issue in the repository.