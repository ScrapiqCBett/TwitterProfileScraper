import asyncio
import json
import re
from fake_useragent import UserAgent
import random
import logging
import os
from pathlib import Path
import aiofiles
import aiohttp
from dotenv import load_dotenv
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeoutError
import sqlite3
import sys
from tqdm.asyncio import tqdm
from ratelimit import limits, sleep_and_retry
import json_log_formatter

# Configure logging
logger = logging.getLogger(__name__)
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.StreamHandler(sys.stdout)
    ]
)
sys.stdout.reconfigure(encoding='utf-8')

formatter = json_log_formatter.JSONFormatter()
file_handler = logging.FileHandler('scraper.log', encoding='utf-8')
file_handler.setFormatter(formatter)
logger.addHandler(file_handler)

# Define project directories and files
BASE_DIR = Path(__file__).parent.parent
MEDIA_DIR = BASE_DIR / 'media'
DB_FILE = BASE_DIR / 'local_data.db'
CONFIG_FILE = BASE_DIR / 'config.json'
COOKIES_FILE = BASE_DIR / 'cookies.json'
ENV_FILE = Path(__file__).parent / '.env'

# Load environment variables
if not ENV_FILE.exists():
    logger.error(f".env file not found at {ENV_FILE}")
    raise FileNotFoundError(f".env file not found at {ENV_FILE}")

load_dotenv(ENV_FILE)
USERNAME = os.getenv('TWITTER_USERNAME')
PASSWORD = os.getenv('TWITTER_PASSWORD')
if not (USERNAME and PASSWORD):
    logger.error("TWITTER_USERNAME and TWITTER_PASSWORD must be set in .env file")
    raise ValueError("TWITTER_USERNAME and TWITTER_PASSWORD must be set in .env file")

# Human-like delays (in seconds)
HUMAN_DELAYS = {
    'initial_load': {'min': 5, 'max': 10},
    'post_scroll': {'min': 3, 'max': 6},
    'refresh_delay': {'min': 7, 'max': 12},
    'between_actions': {'min': 2, 'max': 5},
    'type_char': {'min': 0.1, 'max': 0.3},
    'mouse_move': {'min': 0.2, 'max': 0.6},
    'login_step': {'min': 3, 'max': 6},
    'hover': {'min': 0.5, 'max': 1.5},
    'post_page_load': {'min': 4, 'max': 8},
    'pre_scroll': {'min': 5, 'max': 10}
}

# Load and validate configuration
def validate_config(config):
    """Validate and set default configuration values."""
    defaults = {
        'search_terms': ['#DeFi', '#Crypto', '#Blockchain', '#Web3', '#Bitcoin'],
        'min_followers': 10000,
        'max_profiles': 1000,
        'last_post_days': 90,
        'scrape_posts': True,
        'max_posts_per_profile': 1,
        'headless': False
    }
    for key, value in defaults.items():
        if key not in config:
            config[key] = value
    return config

if CONFIG_FILE.exists():
    try:
        with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
            config = json.load(f)
        config = validate_config(config)
        DEFAULT_SEARCH_TERMS = config.get('search_terms')
        MIN_FOLLOWERS = config.get('min_followers')
        MAX_PROFILES = config.get('max_profiles')
        LAST_POST_DAYS = config.get('last_post_days')
        SCRAPE_POSTS = config.get('scrape_posts')
        MAX_POSTS_PER_PROFILE = config.get('max_posts_per_profile')
        HEADLESS = config.get('headless')
        loaded_delays = config.get('human_delays', {})
        HUMAN_DELAYS.update(loaded_delays)
    except Exception as e:
        logger.warning(f"Failed to load config.json: {e}. Using default configuration.")
        config = validate_config({})
else:
    logger.info(f"config.json not found at {CONFIG_FILE}. Using default configuration.")
    config = validate_config({})
    DEFAULT_SEARCH_TERMS = config['search_terms']
    MIN_FOLLOWERS = config['min_followers']
    MAX_PROFILES = config['max_profiles']
    LAST_POST_DAYS = config['last_post_days']
    SCRAPE_POSTS = config['scrape_posts']
    MAX_POSTS_PER_PROFILE = config['max_posts_per_profile']
    HEADLESS = config['headless']

MEDIA_DIR.mkdir(exist_ok=True, parents=True)

# Anti-detection functions
async def spoof_webgl(page):
    """Spoof WebGL properties to avoid detection."""
    await page.evaluate("""
        () => {
            const getParameter = WebGLRenderingContext.prototype.getParameter;
            WebGLRenderingContext.prototype.getParameter = function(parameter) {
                if (parameter === 37446) return 'ANGLE (Intel, Intel(R) UHD Graphics 620, Direct3D11)';
                if (parameter === 37445) return 'Google Inc.';
                return getParameter.apply(this, arguments);
            };
        }
    """)

async def spoof_canvas(page):
    """Add noise to canvas fingerprinting to avoid detection."""
    await page.evaluate("""
        () => {
            const toDataURL = HTMLCanvasElement.prototype.toDataURL;
            HTMLCanvasElement.prototype.toDataURL = function() {
                const context = this.getContext('2d');
                const imageData = context.getImageData(0, 0, this.width, this.height);
                for (let i = 0; i < imageData.data.length; i += 4) {
                    imageData.data[i] += Math.random() * 2 - 1;
                    imageData.data[i + 1] += Math.random() * 2 - 1;
                    imageData.data[i + 2] += Math.random() * 2 - 1;
                }
                context.putImageData(imageData, 0, 0);
                return toDataURL.apply(this, arguments);
            };
        }
    """)

async def human_mouse_movement(page):
    """Simulate human-like mouse movements."""
    viewport = await page.evaluate('({ width: window.innerWidth, height: window.innerHeight })')
    for _ in range(random.randint(3, 7)):
        x = random.randint(100, viewport['width'] - 100)
        y = random.randint(100, viewport['height'] - 100)
        await page.mouse.move(x, y, steps=random.randint(10, 30))
        await asyncio.sleep(random.uniform(HUMAN_DELAYS['mouse_move']['min'], HUMAN_DELAYS['mouse_move']['max']))
    await page.mouse.wheel(0, random.randint(100, 500))
    await asyncio.sleep(random.uniform(1, 3))

async def human_type(page, selector, text):
    """Simulate human-like typing behavior."""
    await page.focus(selector)
    for char in text:
        await page.keyboard.type(char)
        await asyncio.sleep(random.uniform(HUMAN_DELAYS['type_char']['min'], HUMAN_DELAYS['type_char']['max']))
    if random.random() < 0.1:
        await page.keyboard.press('Backspace')
        await page.keyboard.type(text[-1])

async def random_pause(min_delay=None, max_delay=None):
    """Insert a random delay to mimic human behavior."""
    min_delay = min_delay or HUMAN_DELAYS['between_actions']['min']
    max_delay = max_delay or HUMAN_DELAYS['between_actions']['max']
    delay = random.uniform(min_delay, max_delay)
    await asyncio.sleep(delay)

async def hover_before_click(page, selector):
    """Simulate hovering before clicking an element."""
    try:
        element = await page.query_selector(selector)
        if element:
            bounding_box = await element.bounding_box()
            if bounding_box:
                x = bounding_box['x'] + bounding_box['width'] / 2
                y = bounding_box['y'] + bounding_box['height'] / 2
                await page.mouse.move(x, y, steps=random.randint(10, 20))
                await asyncio.sleep(random.uniform(HUMAN_DELAYS['hover']['min'], HUMAN_DELAYS['hover']['max']))
                await page.mouse.click(x, y)
            else:
                await page.click(selector)
        else:
            logger.warning(f"Element {selector} not found for hover/click")
    except Exception as e:
        logger.error(f"Error during hover/click on {selector}: {e}")

async def check_captcha(page):
    """Check for CAPTCHA presence on the page."""
    captcha_selectors = [
        'iframe[title="reCAPTCHA"]',
        'div[data-testid="captcha"]',
        'div:near(:text("verify you are not a bot"))',
        'div:near(:text("Verify your identity"))',
        'div:near(:text("Something went wrong"))'
    ]
    for selector in captcha_selectors:
        if await page.query_selector(selector):
            logger.warning(f"CAPTCHA detected with selector: {selector}. Waiting for manual resolution.")
            await asyncio.sleep(300)  # TODO: Integrate CAPTCHA-solving service
            return True
    return False

@sleep_and_retry
@limits(calls=30, period=60)
async def safe_goto(page, url, retries=3):
    """Navigate to a URL with retries and CAPTCHA checks."""
    wait_until_options = ['domcontentloaded', 'load', 'networkidle']
    for attempt in range(retries):
        try:
            await page.goto(url, wait_until=random.choice(wait_until_options), timeout=90000)
            await random_pause(HUMAN_DELAYS['post_page_load']['min'], HUMAN_DELAYS['post_page_load']['max'])
            if await check_captcha(page):
                logger.warning(f"CAPTCHA detected on {url}, retrying")
                continue
            if "Something went wrong" in await page.content():
                logger.warning(f"Rate limit or error page detected on {url}. Retrying after delay.")
                await asyncio.sleep(random.uniform(15, 30))
                continue
            logger.info(f"Navigated to {url}")
            await human_mouse_movement(page)
            return True
        except PlaywrightTimeoutError:
            logger.warning(f"Timeout navigating to {url} (attempt {attempt + 1}/{retries})")
            await random_pause(5, 10)
    logger.error(f"Failed to navigate to {url} after {retries} attempts")
    return False

# Database and file operations
def init_db():
    """Initialize SQLite database with required tables."""
    try:
        with sqlite3.connect(DB_FILE) as conn:
            cursor = conn.cursor()
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS search_terms (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    term TEXT NOT NULL UNIQUE,
                    is_hashtag BOOLEAN NOT NULL
                )
            ''')
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS scrape_settings (
                    id INTEGER PRIMARY KEY,
                    max_profiles INTEGER,
                    min_followers INTEGER,
                    max_followers INTEGER,
                    last_post_days INTEGER,
                    scrape_timestamp TEXT
                )
            ''')
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS profiles (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT,
                    handle TEXT NOT NULL UNIQUE,
                    verified TEXT,
                    followers INTEGER,
                    following INTEGER,
                    post_count INTEGER,
                    user_link TEXT,
                    profile_photo_url TEXT,
                    local_profile_photo TEXT,
                    bio_text TEXT,
                    joined_date TEXT,
                    scraped_at TEXT
                )
            ''')
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS posts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    profile_id INTEGER,
                    text TEXT,
                    timestamp TEXT,
                    image_urls TEXT,
                    local_image_paths TEXT,
                    url TEXT NOT NULL UNIQUE,
                    likes INTEGER,
                    retweets INTEGER,
                    comments INTEGER,
                    scraped_at TEXT,
                    FOREIGN KEY (profile_id) REFERENCES profiles (id) ON DELETE CASCADE
                )
            ''')
            cursor.execute("PRAGMA table_info(scrape_settings)")
            columns = [col[1] for col in cursor.fetchall()]
            if 'max_followers' not in columns:
                cursor.execute("ALTER TABLE scrape_settings ADD COLUMN max_followers INTEGER")
                cursor.execute("UPDATE scrape_settings SET max_followers = 15000000 WHERE max_followers IS NULL")
            conn.commit()
        logger.info("Database initialized successfully")
    except Exception as e:
        logger.error(f"Error initializing database: {e}")
        raise

def is_profile_scraped(handle):
    """Check if a profile has already been scraped."""
    try:
        with sqlite3.connect(DB_FILE) as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT handle FROM profiles WHERE handle = ?", (handle,))
            return cursor.fetchone() is not None
    except Exception as e:
        logger.error(f"Error checking if profile {handle} is scraped: {e}")
        return False

def is_post_scraped(url):
    """Check if a post has already been scraped."""
    try:
        with sqlite3.connect(DB_FILE) as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT url FROM posts WHERE url = ?", (url,))
            return cursor.fetchone() is not None
    except Exception as e:
        logger.error(f"Error checking if post {url} is scraped: {e}")
        return False

async def save_to_db(profile_data):
    """Save profile and associated posts to the database."""
    try:
        with sqlite3.connect(DB_FILE) as conn:
            cursor = conn.cursor()
            cursor.execute('''
                INSERT OR REPLACE INTO profiles (name, handle, verified, followers, following, post_count, user_link, profile_photo_url, local_profile_photo, bio_text, joined_date, scraped_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', (
                profile_data.get('name'),
                profile_data.get('username').lstrip('@'),
                'Yes' if profile_data.get('is_verified') else 'No',
                profile_data.get('followers'),
                profile_data.get('following'),
                profile_data.get('post_count'),
                profile_data.get('profile_link'),
                profile_data.get('user_image'),
                profile_data.get('local_profile_photo'),
                profile_data.get('bio_text', 'N/A'),
                profile_data.get('joined_date', 'N/A'),
                profile_data.get('scraped_at')
            ))
            cursor.execute("SELECT id FROM profiles WHERE handle = ?", (profile_data.get('username').lstrip('@'),))
            profile_id = cursor.fetchone()[0]
            posts_inserted_count = 0
            for post in profile_data.get('posts', []):
                if is_post_scraped(post.get('url')):
                    continue
                try:
                    cursor.execute('''
                        INSERT INTO posts (profile_id, text, timestamp, image_urls, local_image_paths, url, likes, retweets, comments, scraped_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ''', (
                        profile_id,
                        post.get('text'),
                        post.get('timestamp'),
                        json.dumps(post.get('image_urls', [])),
                        json.dumps(post.get('local_image_paths', [])),
                        post.get('url'),
                        post.get('likes', 0),
                        post.get('retweets', 0),
                        post.get('comments', 0),
                        post.get('scraped_at')
                    ))
                    posts_inserted_count += 1
                except sqlite3.IntegrityError:
                    logger.warning(f"Post {post.get('url')} could not be inserted: Duplicate or invalid data")
                except Exception as post_e:
                    logger.error(f"Error inserting post {post.get('url')} for profile {profile_data.get('username')}: {post_e}")
            conn.commit()
        logger.info(f"Saved profile {profile_data.get('username')} with {posts_inserted_count} new posts")
    except Exception as e:
        logger.error(f"Error saving to database for {profile_data.get('username')}: {e}")

def sanitize_filename(filename):
    """Sanitize filenames for safe storage."""
    return re.sub(r'[^\w\s.-]', '_', filename).strip().replace(' ', '_')

async def download_media(url, save_path):
    """Download media from a URL and save to the specified path."""
    try:
        sanitized_path = Path(save_path.parent) / sanitize_filename(save_path.name)
        async with aiohttp.ClientSession() as session:
            async with session.get(url) as response:
                if response.status != 200:
                    logger.warning(f"Failed to download media {url}: Status {response.status}")
                    return None
                content = await response.read()
                sanitized_path.parent.mkdir(exist_ok=True, parents=True)
                async with aiofiles.open(sanitized_path, 'wb') as f:
                    await f.write(content)
                return str(sanitized_path)
    except Exception as e:
        logger.error(f"Error downloading media {url}: {e}")
        return None

async def save_to_json(data, filename):
    """Save data to a JSON file."""
    try:
        if not data:
            logger.warning(f"No data to save to {filename}")
            return
        filename.parent.mkdir(exist_ok=True, parents=True)
        async with aiofiles.open(filename, 'w', encoding='utf-8') as f:
            await f.write(json.dumps(data, indent=2, ensure_ascii=False))
    except Exception as e:
        logger.error(f"Failed to save to {filename}: {e}")

async def load_cookies(context):
    """Load cookies from file to restore session."""
    try:
        if COOKIES_FILE.exists():
            async with aiofiles.open(COOKIES_FILE, 'r', encoding='utf-8') as f:
                cookies = json.loads(await f.read())
            await context.add_cookies(cookies)
            logger.info("Cookies loaded successfully")
            return True
        logger.info("No cookies file found")
        return False
    except Exception as e:
        logger.error(f"Error loading cookies: {e}")
        return False

async def save_cookies(context):
    """Save cookies to file for session persistence."""
    try:
        cookies = await context.cookies()
        async with aiofiles.open(COOKIES_FILE, 'w', encoding='utf-8') as f:
            await f.write(json.dumps(cookies, indent=2))
        logger.info("Cookies saved successfully")
    except Exception as e:
        logger.error(f"Error saving cookies: {e}")

async def extract_count_from_text(text):
    """Extract numerical count from text (e.g., '1.2K' to 1200)."""
    if not text:
        return 0
    clean_text = text.replace(',', '').strip()
    match = re.search(r'([\d.]+)([KkMm])?', clean_text)
    if not match:
        return int(clean_text) if clean_text.isdigit() else 0
    value = float(match.group(1))
    multiplier = match.group(2).upper() if match.group(2) else ''
    if multiplier == 'K':
        value *= 1000
    elif multiplier == 'M':
        value *= 1000000
    return int(value)

# Scraper functions
async def ensure_valid_session(page, context, username, password):
    """Ensure a valid session by checking login status or logging in."""
    if not await check_login_status(page):
        logger.info("Session invalid. Attempting re-login.")
        await context.clear_cookies()
        if await login(page, username, password):
            await save_cookies(context)
            return True
        return False
    return True

async def login(page, username, password):
    """Log in to the platform with provided credentials."""
    logger.info("Attempting login to https://x.com")
    login_url = "https://x.com/i/flow/login"
    if not await safe_goto(page, login_url):
        logger.error("Failed to navigate to login page")
        return False

    await spoof_webgl(page)
    await spoof_canvas(page)
    await human_mouse_movement(page)
    await random_pause(HUMAN_DELAYS['post_page_load']['min'], HUMAN_DELAYS['post_page_load']['max'])

    if await check_captcha(page):
        logger.error("CAPTCHA or verification not resolved, login aborted")
        return False

    try:
        username_selectors = [
            'input[autocomplete="username"]',
            'input[name="text"]',
            'input[placeholder="Phone, email, or username"]',
            'input[type="text"]'
        ]
        username_selector = None
        for selector in username_selectors:
            try:
                await page.wait_for_selector(selector, state='visible', timeout=60000)
                username_selector = selector
                break
            except PlaywrightTimeoutError:
                continue

        if not username_selector:
            logger.error("No username input found")
            return False

        await human_type(page, username_selector, username)
        await hover_before_click(page, 'button[role="button"]:has-text("Next")')
        await random_pause(HUMAN_DELAYS['login_step']['min'], HUMAN_DELAYS['login_step']['max'])

        verification_code_selector = 'input[name="text"]'
        try:
            await page.wait_for_selector(verification_code_selector, state='visible', timeout=15000)
            logger.warning("Verification code required. Please enter the code in the browser within 120 seconds.")
            await asyncio.sleep(120)
            await hover_before_click(page, 'button[role="button"]:has-text("Next")')
            await random_pause(HUMAN_DELAYS['login_step']['min'], HUMAN_DELAYS['login_step']['max'])
        except PlaywrightTimeoutError:
            logger.info("No verification code required, proceeding to password input")

        password_selector = 'input[name="password"]'
        try:
            await page.wait_for_selector(password_selector, state='visible', timeout=15000)
            await human_type(page, password_selector, password)
            await hover_before_click(page, 'button[role="button"]:has-text("Log in")')
            await random_pause(HUMAN_DELAYS['login_step']['min'], HUMAN_DELAYS['login_step']['max'])
        except PlaywrightTimeoutError:
            logger.error("Password input not found")
            return False

        try:
            await page.wait_for_selector('div[data-testid="primaryColumn"]', timeout=60000)
            logger.info("Login successful")
            return True
        except PlaywrightTimeoutError:
            logger.error("Login failed: Home feed not detected")
            return False
    except Exception as e:
        logger.error(f"Login error: {e}")
        return False

async def check_login_status(page):
    """Check if the user is logged in."""
    logger.info("Checking login status")
    if not await safe_goto(page, "https://x.com/home"):
        logger.error("Failed to navigate to home page to check login status")
        return False
    try:
        await page.wait_for_selector('div[data-testid="primaryColumn"]', timeout=30000)
        logger.info("User is already logged in")
        return True
    except PlaywrightTimeoutError:
        logger.info("User not logged in")
        return False

async def get_profile_links_from_search(page, search_term, profiles_per_term, processed_handles, all_profile_links):
    """Collect profile links from search results for a given term."""
    profile_links_found = set()
    scroll_attempts = 0
    max_search_scrolls = 30
    stagnant_scrolls = 0
    max_stagnant_scrolls = 8

    term = search_term[0] if isinstance(search_term, tuple) else search_term
    is_hashtag = search_term[1] if isinstance(search_term, tuple) else term.startswith('#')

    if is_hashtag:
        search_query_encoded = re.sub(r'[^a-zA-Z0-9_]', '', term.lstrip('#'))
        search_url = f"https://x.com/search?q=%23{search_query_encoded}&src=typed_query&f=user"
        logger.info(f"Constructed hashtag search URL: {search_url}")
    else:
        search_query = term.replace(' ', '+')
        search_url = f"https://x.com/search?q={search_query}&src=typed_query&f=user"
        logger.info(f"Constructed keyword search URL: {search_url}")

    logger.info(f"Navigating to search results for: '{term}'")
    if not await safe_goto(page, search_url):
        logger.error(f"Failed to navigate to search results for {term}. Skipping.")
        return set()

    try:
        people_tab_selector = 'a[role="tab"][href*="f=user"]'
        await page.wait_for_selector(people_tab_selector, state='attached', timeout=15000)
        is_people_tab_selected = await page.evaluate(
            '(selector) => document.querySelector(selector)?.getAttribute("aria-selected") === "true"',
            people_tab_selector
        )

        if not is_people_tab_selected:
            logger.info(f"Clicking on 'People' tab for {term}")
            await hover_before_click(page, people_tab_selector)
            await page.wait_for_url(lambda url: "f=user" in url, timeout=30000)
            await random_pause(HUMAN_DELAYS['post_page_load']['min'], HUMAN_DELAYS['post_page_load']['max'])
            logger.info(f"Successfully navigated to 'People' tab for {term}")

        await page.wait_for_selector('div[data-testid="primaryColumn"]', timeout=30000)
    except PlaywrightTimeoutError:
        logger.warning(f"Search results or 'People' tab not loaded for {term}. Proceeding cautiously.")
    except Exception as e:
        logger.error(f"Error navigating to 'People' tab for {term}: {e}")

    while scroll_attempts < max_search_scrolls and stagnant_scrolls < max_stagnant_scrolls and len(profile_links_found) < profiles_per_term:
        await random_pause(HUMAN_DELAYS['pre_scroll']['min'], HUMAN_DELAYS['pre_scroll']['max'])
        previous_scroll_height = await page.evaluate("document.body.scrollHeight")

        try:
            profile_cells = await page.query_selector_all('button[data-testid="UserCell"]')
            if not profile_cells:
                logger.warning(f"No 'UserCell' buttons found for {term} on scroll attempt {scroll_attempts + 1}")
        except PlaywrightTimeoutError:
            logger.warning(f"Timeout waiting for UserCell elements for {term} on scroll attempt {scroll_attempts + 1}")
            profile_cells = []

        found_profiles_on_this_scroll = 0
        for cell_element in profile_cells:
            try:
                link_element = await cell_element.query_selector('a[href^="/"][role="link"]')
                if not link_element:
                    continue
                href = await link_element.get_attribute('href')
                if href and re.match(r'^/[a-zA-Z0-9_]+$', href):
                    handle = href.split('/')[-1].lstrip('@')
                    profile_link = f"https://x.com/{handle}"
                    if (handle not in processed_handles and
                            profile_link not in profile_links_found and
                            profile_link not in all_profile_links and
                            not is_profile_scraped(handle)):
                        profile_links_found.add(profile_link)
                        found_profiles_on_this_scroll += 1
                        logger.info(f"Collected new unique profile: {profile_link}")
                        if len(all_profile_links) + len(profile_links_found) >= profiles_per_term:
                            logger.info(f"Reached profiles_per_term limit ({profiles_per_term}) for {term}. Stopping.")
                            return profile_links_found
                    else:
                        continue
            except Exception as e:
                logger.warning(f"Error processing profile link for {term}: {e}")
                continue

        if found_profiles_on_this_scroll == 0:
            stagnant_scrolls += 1
            logger.warning(f"No new profiles found for {term}. Stagnant scrolls: {stagnant_scrolls}/{max_stagnant_scrolls}")
        else:
            stagnant_scrolls = 0
            logger.info(f"Found {found_profiles_on_this_scroll} new profiles for {term}")

        await page.evaluate("window.scrollBy(0, window.innerHeight * 0.9);")
        await random_pause(HUMAN_DELAYS['post_scroll']['min'], HUMAN_DELAYS['post_scroll']['max'])
        await page.wait_for_timeout(2000)
        scroll_attempts += 1

        current_scroll_height = await page.evaluate("document.body.scrollHeight")
        if current_scroll_height <= previous_scroll_height and found_profiles_on_this_scroll == 0:
            stagnant_scrolls += 1
            if stagnant_scrolls >= max_stagnant_scrolls:
                logger.info(f"Reached max stagnant scrolls for {term}. Stopping collection.")
                break

    logger.info(f"Finished collecting profile links for {term}: {len(profile_links_found)} unique links")
    return profile_links_found

async def scrape_profile(page, min_followers=10000, max_followers=15000000, last_post_days=90, scrape_posts=True, max_posts_per_profile=10):
    """Scrape profile details and posts within specified criteria."""
    try:
        handle_match = re.search(r'x\.com/([^/]+)$', page.url)
        if not handle_match:
            logger.error(f"Could not extract handle from URL: {page.url}")
            return None
        handle = handle_match.group(1)
        profile_link = page.url
        logger.info(f"Scraping profile details for {handle}")
        await human_mouse_movement(page)
        await random_pause(HUMAN_DELAYS['post_page_load']['min'], HUMAN_DELAYS['post_page_load']['max'])

        try:
            await page.wait_for_selector('div[data-testid="UserName"]', timeout=30000)
        except PlaywrightTimeoutError:
            logger.warning(f"Profile content not loaded for {handle}. Refreshing...")
            await page.reload(wait_until='domcontentloaded')
            await random_pause(HUMAN_DELAYS['refresh_delay']['min'], HUMAN_DELAYS['refresh_delay']['max'])
            try:
                await page.wait_for_selector('div[data-testid="UserName"]', timeout=30000)
            except PlaywrightTimeoutError:
                logger.error(f"Profile content still not loaded for {handle}")
                return None

        name_selector = 'div[data-testid="UserName"] span.css-1jxf684.r-bcqeeo.r-1ttztb7.r-qvutc0.r-poiln3'
        name_element = await page.query_selector(name_selector)
        name = await name_element.inner_text() if name_element else "Unknown"

        verified = False
        for selector in [
            'svg[data-testid="icon-verified"]',
            'svg[aria-label="Verified account"]',
            'div:near(:text("Verified")) svg'
        ]:
            if await page.query_selector(selector):
                verified = True
                break

        followers_count = 0
        followers_selectors = [
            'a[href*="/verified_followers"] span.css-1jxf684.r-bcqeeo.r-1ttztb7.r-qvutc0.r-poiln3.r-1b43r93.r-1cwl3u0.r-b88u0q',
            'a[href*="/followers"] span.css-1jxf684'
        ]
        for selector in followers_selectors:
            try:
                followers_element = await page.query_selector(selector)
                if followers_element:
                    followers_text = await followers_element.inner_text()
                    followers_count = await extract_count_from_text(followers_text)
                    break
            except Exception as e:
                logger.warning(f"Followers selector '{selector}' failed for {handle}: {e}")
        if followers_count == 0:
            logger.warning(f"Could not extract followers count for {handle}, defaulting to 0")

        if followers_count < min_followers:
            logger.info(f"Skipping {handle}: {followers_count} followers < {min_followers}")
            return None
        if max_followers and followers_count > max_followers:
            logger.info(f"Skipping {handle}: {followers_count} followers > {max_followers}")
            return None

        following_count = 0
        following_selectors = [
            'a[href*="/following"] span.css-1jxf684.r-bcqeeo.r-1ttztb7.r-qvutc0.r-poiln3.r-1b43r93.r-1cwl3u0.r-b88u0q',
            'a[href*="/following"] span.css-1jxf684'
        ]
        for selector in following_selectors:
            try:
                following_element = await page.query_selector(selector)
                if following_element:
                    following_text = await following_element.inner_text()
                    following_count = await extract_count_from_text(following_text)
                    break
            except Exception as e:
                logger.warning(f"Following selector '{selector}' failed for {handle}: {e}")
        if following_count == 0:
            logger.warning(f"Could not extract following count for {handle}, defaulting to 0")

        post_count = 0
        post_count_selectors = [
            'div.css-146c3p1.r-dnmrzs.r-1udh08x.r-1udbk01.r-3s2u2q.r-bcqeeo.r-1ttztb7.r-qvutc0.r-37j5jr.r-n6v787.r-1cwl3u0.r-16dba41',
            'div[data-testid="PrimaryColumn"] div.r-1udh08x span.css-1jxf684.r-bcqeeo.r-qvutc0.r-poiln3.r-1b43r93',
            'div[aria-label][role="tablist"] > div:nth-child(1) span.r-qvutc0'
        ]
        for selector in post_count_selectors:
            try:
                posts_element = await page.query_selector(selector)
                if posts_element:
                    posts_text = await posts_element.inner_text()
                    match = re.search(r'([\d.,]+)\s*(?:Posts|Tweets)?', posts_text, re.IGNORECASE)
                    if match:
                        post_count = await extract_count_from_text(match.group(1))
                        break
            except Exception as e:
                logger.warning(f"Post count selector '{selector}' failed for {handle}: {e}")
        if post_count == 0:
            logger.warning(f"Could not extract initial profile post count for {handle}, defaulting to 0.")

        bio_element = await page.query_selector('div[data-testid="UserDescription"]')
        bio_text = await bio_element.inner_text() if bio_element else "N/A"

        joined_date_element = await page.query_selector('span[data-testid="UserJoinDate"]')
        joined_date = await joined_date_element.inner_text() if joined_date_element else "N/A"

        profile_photo_url = None
        local_profile_photo = None
        profile_photo_selectors = [
            f'div[data-testid="UserAvatar-Container-{handle}"] img.css-9pa8cd',
            'div[data-testid="UserProfileHeader_Items"] img[src*="profile_images"]',
            'img[alt="Profile photo"]'
        ]
        for selector in profile_photo_selectors:
            try:
                profile_photo_element = await page.query_selector(selector)
                if profile_photo_element:
                    profile_photo_url = await profile_photo_element.get_attribute('src')
                    if profile_photo_url:
                        profile_photo_url = profile_photo_url.replace('_normal', '_400x400').replace('_bigger', '_400x400')
                        profile_media_dir = MEDIA_DIR / handle
                        timestamp = datetime.now(tz=ZoneInfo("UTC")).strftime("%Y%m%d%H%M%S")
                        filename = profile_media_dir / f"{sanitize_filename(handle)}_profile_photo_{timestamp}_{random.randint(1000, 9999)}.jpg"
                        local_profile_photo = await download_media(profile_photo_url, filename)
                        break
            except Exception as e:
                logger.warning(f"Profile photo selector '{selector}' failed for {handle}: {e}")
        if not profile_photo_url:
            profile_photo_url = "https://via.placeholder.com/150"

        username_display_element = await page.query_selector('div[data-testid="UserName"] div:nth-child(2) div:nth-child(1) span')
        username = await username_display_element.inner_text() if username_display_element else f"@{handle}"

        profile_data = {
            "name": name,
            "username": username,
            "handle": handle,
            "is_verified": verified,
            "followers": followers_count,
            "following": following_count,
            "post_count": post_count,
            "profile_link": profile_link,
            "user_image": profile_photo_url,
            "local_profile_photo": local_profile_photo,
            "bio_text": bio_text,
            "joined_date": joined_date,
            "scraped_at": datetime.now(tz=ZoneInfo("UTC")).isoformat(),
            "posts": []
        }

        if scrape_posts:
            logger.info(f"Scraping posts for {handle} (max: {max_posts_per_profile}, last {last_post_days} days)")
            posts_scraped = 0
            posts_checked = 0
            max_posts_to_check = 2  # Limit to checking 2 posts for recency
            last_post_date_threshold = datetime.now(ZoneInfo("UTC")) - timedelta(days=last_post_days)
            current_session_posts = set()
            recent_post_found = False

            await page.evaluate("window.scrollBy(0, window.innerHeight * 0.8);")
            await random_pause(HUMAN_DELAYS['post_scroll']['min'], HUMAN_DELAYS['post_scroll']['max'])

            tweet_selectors = [
                'article[data-testid="tweet"]',
                'div[data-testid="tweet"]',
            ]
            tweets = []
            for selector in tweet_selectors:
                try:
                    await page.wait_for_selector(selector, state='attached', timeout=5000)
                    tweets.extend(await page.query_selector_all(selector))
                    if tweets:
                        break
                except PlaywrightTimeoutError:
                    continue

            if not tweets:
                logger.info(f"No posts found for {handle}. Skipping post scraping.")
                return profile_data

            # Check first two posts for recency
            for tweet_element in tweets:
                if posts_checked >= max_posts_to_check:
                    break
                post_url = None
                try:
                    tweet_link_element = await tweet_element.query_selector('a[href*="/status/"]:has(time)')
                    if tweet_link_element:
                        post_path = await tweet_link_element.get_attribute('href')
                        if '?' in post_path:
                            post_path = post_path.split('?')[0]
                        post_url = f"https://x.com{post_path}"
                    if not post_url:
                        posts_checked += 1
                        continue
                    if post_url in current_session_posts or is_post_scraped(post_url):
                        posts_checked += 1
                        continue
                    time_element = await tweet_element.query_selector('time')
                    post_timestamp_str = await time_element.get_attribute('datetime') if time_element else None
                    if post_timestamp_str:
                        try:
                            post_timestamp = datetime.fromisoformat(post_timestamp_str.replace('Z', '+00:00')).astimezone(ZoneInfo("UTC"))
                            posts_checked += 1
                            if (datetime.now(ZoneInfo("UTC")) - post_timestamp).days > last_post_days:
                                logger.info(f"Skipping older post by {handle}: {post_timestamp.date()} is older than {last_post_days} days (checked {posts_checked}/{max_posts_to_check})")
                                continue
                            recent_post_found = True
                            break
                        except ValueError:
                            logger.warning(f"Could not parse timestamp '{post_timestamp_str}' for post {post_url}")
                            posts_checked += 1
                            continue
                    else:
                        posts_checked += 1
                        continue
                except Exception as e:
                    logger.warning(f"Error checking post for {handle}: {e}")
                    posts_checked += 1
                    continue

            if not recent_post_found:
                logger.info(f"Skipping {handle}: No recent posts found within {last_post_days} days after checking {posts_checked} posts")
                return profile_data

            # Scrape posts if a recent post is found
            scroll_attempts = 0
            max_scroll_attempts = 20
            while scroll_attempts < max_scroll_attempts and posts_scraped < max_posts_per_profile:
                tweets = []
                for selector in tweet_selectors:
                    try:
                        await page.wait_for_selector(selector, state='attached', timeout=5000)
                        tweets.extend(await page.query_selector_all(selector))
                        if tweets:
                            break
                    except PlaywrightTimeoutError:
                        continue

                if not tweets and scroll_attempts > 0:
                    logger.warning(f"No more tweets found for {handle} on scroll attempt {scroll_attempts + 1}. Stopping post scraping.")
                    break

                for tweet_element in tweets:
                    if posts_scraped >= max_posts_per_profile:
                        break
                    post_url = None
                    try:
                        tweet_link_element = await tweet_element.query_selector('a[href*="/status/"]:has(time)')
                        if tweet_link_element:
                            post_path = await tweet_link_element.get_attribute('href')
                            if '?' in post_path:
                                post_path = post_path.split('?')[0]
                            post_url = f"https://x.com{post_path}"
                        if not post_url:
                            continue
                        if post_url in current_session_posts or is_post_scraped(post_url):
                            continue
                        time_element = await tweet_element.query_selector('time')
                        post_timestamp_str = await time_element.get_attribute('datetime') if time_element else None
                        post_timestamp = None
                        if post_timestamp_str:
                            try:
                                post_timestamp = datetime.fromisoformat(post_timestamp_str.replace('Z', '+00:00')).astimezone(ZoneInfo("UTC"))
                                if (datetime.now(ZoneInfo("UTC")) - post_timestamp).days > last_post_days:
                                    continue
                            except ValueError:
                                logger.warning(f"Could not parse timestamp '{post_timestamp_str}' for post {post_url}")
                                continue
                        else:
                            continue
                        text_element = await tweet_element.query_selector('div[data-testid="tweetText"]') or \
                                       await tweet_element.query_selector('div[data-testid="tweet-text"]')
                        post_text = await text_element.inner_text() if text_element else ""
                        if not post_text:
                            alt_text_elements = await tweet_element.query_selector_all('span.css-1jxf684.r-bcqeeo.r-qvutc0')
                            post_text = " ".join([await e.text_content() for e in alt_text_elements if await e.text_content()]).strip()
                        if not post_text:
                            logger.warning(f"No text found for post {post_url}")
                        image_urls = []
                        local_image_paths = []
                        image_elements = await tweet_element.query_selector_all('div[data-testid="tweetPhoto"] img[src*="media"]')
                        if not image_elements:
                            image_elements = await tweet_element.query_selector_all('img[src*="media"]:not([src*="profile_images"]):not([src*="emoji"])')
                        for img in image_elements:
                            img_url = await img.get_attribute('src')
                            if img_url:
                                image_urls.append(img_url)
                                img_filename = MEDIA_DIR / handle / 'posts' / f"{sanitize_filename(post_url.split('/')[-1])}_{datetime.now().strftime('%Y%m%d%H%M%S%f')}_{random.randint(1000, 9999)}.jpg"
                                local_path = await download_media(img_url, img_filename)
                                if local_path:
                                    local_image_paths.append(local_path)
                        post_data = {
                            "text": post_text,
                            "timestamp": post_timestamp.isoformat() if post_timestamp else None,
                            "image_urls": image_urls,
                            "local_image_paths": local_image_paths,
                            "url": post_url,
                            "likes": 0,
                            "retweets": 0,
                            "comments": 0,
                            "handle": profile_data['username'],
                            "scraped_at": datetime.now(tz=ZoneInfo("UTC")).isoformat()
                        }
                        for metric, primary_selector, fallback_selector in [
                            ('likes', 'button[data-testid="like"] span[data-testid="app-text-transition-container"]', 'div[data-testid="like"] span.css-1jxf684'),
                            ('retweets', 'button[data-testid="retweet"] span[data-testid="app-text-transition-container"]', 'div[data-testid="retweet"] span.css-1jxf684'),
                            ('comments', 'button[data-testid="reply"] span[data-testid="app-text-transition-container"]', 'div[data-testid="reply"] span.css-1jxf684')
                        ]:
                            try:
                                element = await tweet_element.query_selector(primary_selector)
                                if not element:
                                    element = await tweet_element.query_selector(fallback_selector)
                                if element:
                                    count_text = await element.inner_text()
                                    post_data[metric] = await extract_count_from_text(count_text)
                            except Exception as e:
                                logger.warning(f"Error extracting {metric} for post {post_url}: {e}")
                        profile_data['posts'].append(post_data)
                        current_session_posts.add(post_url)
                        posts_scraped += 1
                        logger.info(f"Scraped post {posts_scraped} for {handle}: {post_url} (Likes: {post_data['likes']})")
                    except Exception as e:
                        logger.warning(f"Error scraping a specific post for {handle} (URL: {post_url if 'post_url' in locals() else 'N/A'}): {e}")
                        continue
                if posts_scraped >= max_posts_per_profile:
                    break
                await page.evaluate("window.scrollBy(0, window.innerHeight * 0.8);")
                await random_pause(HUMAN_DELAYS['post_scroll']['min'], HUMAN_DELAYS['post_scroll']['max'])
                await page.wait_for_timeout(random.randint(3000, 7000))
                scroll_attempts += 1
            logger.info(f"Finished scraping profile {handle}. Total posts collected: {len(profile_data['posts'])}")
        return profile_data
    except Exception as e:
        logger.error(f"Critical error scraping profile {handle}: {e}")
        return None

@sleep_and_retry
@limits(calls=30, period=60)
async def scrape_data(search_terms=None, max_profiles=MAX_PROFILES, min_followers=MIN_FOLLOWERS,
                      max_followers=15000000, last_post_days=LAST_POST_DAYS, scrape_posts=SCRAPE_POSTS,
                      max_posts_per_profile=MAX_POSTS_PER_PROFILE):
    """Scrape profiles and posts based on search terms and criteria."""
    start_time = datetime.now(tz=ZoneInfo("UTC")).isoformat()
    user_agent = UserAgent().random
    logger.info(f"Starting scrape with User-Agent: {user_agent}")

    search_terms_list = []
    if search_terms:
        if isinstance(search_terms, str):
            search_terms_list = [(term.strip(), term.strip().startswith('#')) for term in search_terms.split(',') if term.strip()]
        elif isinstance(search_terms, list):
            for item in search_terms:
                if isinstance(item, tuple) and len(item) == 2:
                    term_str = item[0]
                    if isinstance(term_str, str) and term_str.strip():
                        search_terms_list.append(item)
                elif isinstance(item, str) and item.strip():
                    search_terms_list.append((item.strip(), item.strip().startswith('#')))
        else:
            logger.warning(f"Unsupported search_terms format: {type(search_terms)}. Using default terms.")
    if not search_terms_list:
        logger.warning("No valid search terms provided. Using default terms.")
        search_terms_list = [(term, term.startswith('#')) for term in DEFAULT_SEARCH_TERMS if isinstance(term, str) and term.strip()]

    if not search_terms_list:
        logger.error("No search terms available after processing. Cannot proceed with scraping.")
        return {
            'error': 'No valid search terms provided',
            'profiles': [],
            'total_profiles_scraped': 0,
            'scrape_start_time': start_time
        }

    async with async_playwright() as p:
        browser = None
        try:
            browser = await p.chromium.launch(headless=HEADLESS, args=[
                '--no-sandbox',
                '--disable-setuid-sandbox',
                '--disable-blink-features=AutomationControlled',
                f'--user-agent={user_agent}',
                '--window-size=1920,1080',
                '--disable-gpu',
                '--enable-features=NetworkService,NetworkServiceInProcess'
            ])
            context = await browser.new_context(
                user_agent=user_agent,
                viewport={'width': random.randint(1000, 1920), 'height': random.randint(700, 1080)},
                java_script_enabled=True,
                accept_downloads=True,
                locale='en-US',
                timezone_id='America/New_York',
                permissions=['clipboard-read', 'clipboard-write']
            )
            await context.add_init_script("""
                Object.defineProperty(navigator, 'webdriver', { get: () => false });
                Object.defineProperty(navigator, 'plugins', { get: () => [1, 2, 3, 4, 5] });
                Object.defineProperty(navigator, 'languages', { get: () => ['en-US', 'en'] });
                Object.defineProperty(navigator, 'mimeTypes', { get: () => [1, 2, 3, 4, 5] });
                window.chrome = { runtime: {}, loadTimes: {}, csi: {} };
            """)
            page = await context.new_page()
            await spoof_webgl(page)
            await spoof_canvas(page)
            if not await load_cookies(context) or not await check_login_status(page):
                logger.info("Cookies not found or invalid. Attempting full login.")
                if not await login(page, USERNAME, PASSWORD):
                    logger.critical("Failed to log in. Exiting scraper.")
                    await browser.close()
                    return {
                        'error': 'Login failed',
                        'profiles': [],
                        'total_profiles_scraped': 0,
                        'scrape_start_time': start_time
                    }
                await save_cookies(context)
            else:
                logger.info("Session restored using cookies.")
            init_db()
            processed_handles = set()
            all_profile_links = set()
            profiles_per_term = max_profiles // max(1, len(search_terms_list))  # Distribute profiles evenly
            for term in tqdm(search_terms_list, desc="Collecting Profile Links"):
                remaining_profiles = max_profiles - len(all_profile_links)
                profiles_to_collect = min(profiles_per_term, remaining_profiles)
                logger.info(f"Collecting up to {profiles_to_collect} profile links for term: {term}")
                links = await get_profile_links_from_search(
                    page,
                    term,
                    profiles_to_collect,
                    processed_handles,
                    all_profile_links
                )
                all_profile_links.update(links)
                logger.info(f"Collected {len(links)} new links for '{term}'. Total unique links: {len(all_profile_links)}")
                if len(all_profile_links) >= max_profiles:
                    logger.info(f"Reached overall max_profiles ({max_profiles}). Stopping.")
                    break
            logger.info(f"Total unique profile links collected: {len(all_profile_links)}")
            final_scraped_profiles_data = []
            scraped_profiles_count = 0
            profiles_to_process = list(all_profile_links)
            random.shuffle(profiles_to_process)
            for profile_link in tqdm(profiles_to_process, desc="Scraping Profiles"):
                if scraped_profiles_count >= max_profiles:
                    logger.info(f"Reached overall max_profiles ({max_profiles}). Stopping profile scraping.")
                    break
                profile_handle = profile_link.split('/')[-1].lstrip('@')
                if profile_handle in processed_handles or is_profile_scraped(profile_handle):
                    logger.info(f"Profile {profile_handle} already processed or exists in DB. Skipping.")
                    continue
                logger.info(f"Navigating to scrape profile: {profile_link}")
                if not await safe_goto(page, profile_link):
                    logger.warning(f"Failed to navigate to {profile_link}. Skipping.")
                    continue
                profile_data = await scrape_profile(
                    page,
                    min_followers=min_followers,
                    max_followers=max_followers,
                    last_post_days=last_post_days,
                    scrape_posts=scrape_posts,
                    max_posts_per_profile=max_posts_per_profile
                )
                if profile_data:
                    await save_to_db(profile_data)
                    processed_handles.add(profile_data['handle'])
                    final_scraped_profiles_data.append(profile_data)
                    scraped_profiles_count += 1
                    logger.info(f"Successfully scraped and saved profile: {profile_data['username']}. Total scraped: {scraped_profiles_count}")
                else:
                    logger.info(f"Profile {profile_handle} did not meet criteria or failed during scraping.")
                await random_pause()
            logger.info(f"Scraping completed. Total unique profiles scraped and saved: {scraped_profiles_count}")
            return {
                'profiles': final_scraped_profiles_data,
                'total_profiles_scraped': scraped_profiles_count,
                'scrape_start_time': start_time,
                'error': None
            }
        except Exception as e:
            logger.error(f"Unexpected error during scraping: {e}")
            return {
                'error': str(e),
                'profiles': [],
                'total_profiles_scraped': 0,
                'scrape_start_time': start_time
            }
        finally:
            if browser:
                await browser.close()
                logger.info("Browser closed")

if __name__ == '__main__':
    import signal
    def handle_shutdown(signum, frame):
        logger.info("Received shutdown signal. Exiting gracefully.")
        sys.exit(0)
    signal.signal(signal.SIGINT, handle_shutdown)
    signal.signal(signal.SIGTERM, handle_shutdown)
    try:
        asyncio.run(scrape_data(
            search_terms=['tesla', '#btc'],
            max_profiles=100,
            min_followers=200,
            scrape_posts=True,
            max_posts_per_profile=1
        ))
    except KeyboardInterrupt:
        logger.info("KeyboardInterrupt received. Shutting down gracefully.")
        sys.exit(0)
    except Exception as e:
        logger.error(f"Script crashed: {str(e)}")
        sys.exit(1)