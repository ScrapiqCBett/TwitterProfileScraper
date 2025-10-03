from flask import Flask, request, jsonify, render_template, send_file
from flask_cors import CORS
import logging
import sys
from pathlib import Path
import sqlite3
import io
import json
from datetime import datetime, timezone
from XScraperScript.scraper import scrape_data, init_db
import asyncio

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('app.log', encoding='utf-8'),
        logging.StreamHandler(sys.stdout)
    ]
)
sys.stdout.reconfigure(encoding='utf-8')
logger = logging.getLogger(__name__)

app = Flask(__name__, template_folder='frontend/templates', static_folder='frontend/static')
CORS(app, resources={r"/*": {"origins": "*"}})  # Explicitly allow all origins for development

# Database setup
BASE_DIR = Path(__file__).parent
DB_FILE = BASE_DIR / 'local_data.db'

def validate_hashtag(hashtag):
    """Validate hashtag: must start with # and have at least one character after."""
    if not hashtag:
        return False, "Hashtag cannot be empty."
    hashtag = hashtag.strip().lower()
    if not hashtag.startswith('#'):
        return False, "Hashtag must start with '#'."
    if len(hashtag) < 2:
        return False, "Hashtag must have at least one character after '#'."
    return True, hashtag

def validate_settings(data):
    """Validate scrape settings."""
    max_profiles = data.get('max_profiles')
    min_followers = data.get('min_followers')
    max_followers = data.get('max_followers')
    last_post_days = data.get('last_post_days')

    if not isinstance(max_profiles, int) or max_profiles < 1:
        return False, "Max profiles must be an integer greater than 0."
    if not isinstance(min_followers, int) or min_followers < 0:
        return False, "Min follower count must be an integer >= 0."
    if max_followers is not None and (not isinstance(max_followers, int) or max_followers < 0):
        return False, "Max follower count must be an integer >= 0 or null."
    if max_followers is not None and max_followers < min_followers:
        return False, "Max follower count cannot be less than min follower count."
    if not isinstance(last_post_days, int) or last_post_days < 1:
        return False, "Last post days must be an integer greater than 0."
    return True, None

def run_scrape_data_sync(search_terms, max_profiles, min_followers, max_followers, last_post_days, scrape_posts, max_posts_per_profile):
    """Runs scrape_data in a new event loop. Use this for blocking calls."""
    try:
        loop = asyncio.get_event_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
    return loop.run_until_complete(scrape_data(
        search_terms=search_terms,
        max_profiles=max_profiles,
        min_followers=min_followers,
        max_followers=max_followers,
        last_post_days=last_post_days,
        scrape_posts=scrape_posts,
        max_posts_per_profile=max_posts_per_profile
    ))

async def transform_scrape_data_for_frontend(scrape_result):
    """Transforms scraper output for front-end compatibility."""
    if 'error' in scrape_result and scrape_result['error'] is not None:
        return {'status': 'error', 'message': scrape_result['error']}

    transformed = {
        'posts': [],
        'profiles': [],
    }

    for profile in scrape_result.get('profiles', []):
        profile_entry = {
            'name': profile.get('name', ''),
            'handle': profile.get('username', '').lstrip('@'),
            'user_link': profile.get('profile_link', ''),
            'followers': profile.get('followers', 0),
            'following': profile.get('following', 0),
            'post_count': profile.get('post_count', 0),
            'verified': 'Yes' if profile.get('is_verified', False) else 'No',
            'profile_photo_url': profile.get('user_image', ''),
            'local_profile_photo': profile.get('local_profile_photo', ''),
            'bio_text': profile.get('bio_text', 'N/A'),
            'joined_date': profile.get('joined_date', 'N/A')
        }
        transformed['profiles'].append(profile_entry)

        for post in profile.get('posts', []):
            transformed['posts'].append({
                'name': profile.get('name', ''),
                'handle': profile.get('username', '').lstrip('@'),
                'verified': 'Yes' if profile.get('is_verified', False) else 'No',
                'followers': profile.get('followers', 0),
                'following': profile.get('following', 0),
                'post_count': profile.get('post_count', 0),
                'user_link': profile.get('profile_link', ''),
                'profile_photo_url': profile.get('user_image', ''),
                'text': post.get('text', ''),
                'timestamp': post.get('timestamp', ''),
                'image_urls': post.get('image_urls', []),
                'local_image_paths': post.get('local_image_paths', []),
                'url': post.get('url', ''),
                'likes': post.get('likes', 0),
                'retweets': post.get('retweets', 0),
                'comments': post.get('comments', 0)
            })

    return transformed

@app.route('/')
def index():
    logger.info("Serving root index page")
    return render_template('index.html')

@app.route('/search_terms', methods=['GET'])
def get_search_terms():
    """Returns unified list of search terms (keywords and hashtags) for the frontend."""
    try:
        with sqlite3.connect(DB_FILE) as conn:
            cursor = conn.cursor()
            cursor.execute('SELECT term, is_hashtag FROM search_terms')
            search_terms = [{'term': row[0], 'is_hashtag': bool(row[1])} for row in cursor.fetchall()]
            logger.info(f"GET /search_terms: Retrieved {len(search_terms)} search terms")
            return jsonify({
                'status': 'success',
                'search_terms': search_terms
            })
    except Exception as e:
        logger.error(f"Error retrieving search terms: {e}", exc_info=True)
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/keywords', methods=['GET', 'POST', 'DELETE'])
def manage_keywords():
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
            conn.commit()
            if request.method == 'POST':
                data = request.get_json()
                logger.info(f"POST /keywords: Received data: {data}")
                if not data or 'keyword' not in data:
                    logger.warning("POST /keywords: No keyword provided")
                    return jsonify({'status': 'error', 'message': 'Keyword is required'}), 400
                keyword = data.get('keyword', '').strip().lower()
                if not keyword:
                    logger.warning("POST /keywords: Empty keyword provided")
                    return jsonify({'status': 'error', 'message': 'Keyword cannot be empty'}), 400
                if keyword.startswith('#'):
                    logger.warning(f"POST /keywords: Invalid keyword '{keyword}': Keywords cannot start with '#'")
                    return jsonify({'status': 'error', 'message': "Keywords cannot start with '#'. Use the hashtag endpoint."}), 400
                cursor.execute('INSERT OR IGNORE INTO search_terms (term, is_hashtag) VALUES (?, 0)', (keyword,))
                conn.commit()
                logger.info(f"POST /keywords: Added keyword '{keyword}'")
                return jsonify({'status': 'success', 'message': f"Keyword '{keyword}' added successfully"})
            elif request.method == 'DELETE':
                cursor.execute('DELETE FROM search_terms WHERE is_hashtag = 0')
                conn.commit()
                logger.info("DELETE /keywords: Cleared all keywords")
                return jsonify({'status': 'success', 'message': 'All keywords cleared successfully'})
            cursor.execute('SELECT term FROM search_terms WHERE is_hashtag = 0')
            keywords = [row[0] for row in cursor.fetchall()]
            logger.info(f"GET /keywords: Retrieved {len(keywords)} keywords")
            return jsonify({
                'status': 'success',
                'keywords': keywords
            })
    except Exception as e:
        logger.error(f"Error managing keywords: {e}", exc_info=True)
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/hashtags', methods=['GET', 'POST', 'DELETE'])
def manage_hashtags():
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
            conn.commit()
            if request.method == 'POST':
                data = request.get_json()
                if not data or 'hashtag' not in data:
                    logger.warning("POST /hashtags: No hashtag provided in request")
                    return jsonify({'status': 'error', 'message': 'Hashtag is required'}), 400
                hashtag = data.get('hashtag', '').strip().lower()
                logger.info(f"POST /hashtags: Received hashtag: {hashtag}")
                is_valid, result = validate_hashtag(hashtag)
                if not is_valid:
                    logger.warning(f"POST /hashtags: Invalid hashtag '{hashtag}': {result}")
                    return jsonify({'status': 'error', 'message': result}), 400
                hashtag = result  # Use validated hashtag
                cursor.execute('INSERT OR IGNORE INTO search_terms (term, is_hashtag) VALUES (?, 1)', (hashtag,))
                conn.commit()
                logger.info(f"POST /hashtags: Added hashtag '{hashtag}'")
                return jsonify({'status': 'success', 'message': f"Hashtag '{hashtag}' added successfully"})
            elif request.method == 'DELETE':
                cursor.execute('DELETE FROM search_terms WHERE is_hashtag = 1')
                conn.commit()
                logger.info("DELETE /hashtags: Cleared all hashtags")
                return jsonify({'status': 'success', 'message': 'All hashtags cleared successfully'})
            cursor.execute('SELECT term FROM search_terms WHERE is_hashtag = 1')
            hashtags = [row[0] for row in cursor.fetchall()]
            logger.info(f"GET /hashtags: Retrieved {len(hashtags)} hashtags")
            return jsonify({
                'status': 'success',
                'hashtags': hashtags
            })
    except Exception as e:
        logger.error(f"Error managing hashtags: {e}", exc_info=True)
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/delete_keyword/<keyword>', methods=['DELETE'])
def delete_keyword(keyword):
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
            conn.commit()
            cursor.execute('DELETE FROM search_terms WHERE term = ? AND is_hashtag = 0', (keyword,))
            if cursor.rowcount == 0:
                logger.warning(f"DELETE /delete_keyword/{keyword}: Keyword not found")
                return jsonify({'status': 'error', 'message': f"Keyword '{keyword}' not found"}), 404
            conn.commit()
            logger.info(f"DELETE /delete_keyword/{keyword}: Deleted keyword")
            return jsonify({'status': 'success', 'message': f"Keyword '{keyword}' deleted successfully"})
    except Exception as e:
        logger.error(f"Error deleting keyword {keyword}: {e}", exc_info=True)
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/delete_hashtag/<hashtag>', methods=['DELETE'])
def delete_hashtag(hashtag):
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
            conn.commit()
            cursor.execute('DELETE FROM search_terms WHERE term = ? AND is_hashtag = 1', (hashtag,))
            if cursor.rowcount == 0:
                logger.warning(f"DELETE /delete_hashtag/{hashtag}: Hashtag not found")
                return jsonify({'status': 'error', 'message': f"Hashtag '{hashtag}' not found"}), 404
            conn.commit()
            logger.info(f"DELETE /delete_hashtag/{hashtag}: Deleted hashtag")
            return jsonify({'status': 'success', 'message': f"Hashtag '{hashtag}' deleted successfully"})
    except Exception as e:
        logger.error(f"Error deleting hashtag {hashtag}: {e}", exc_info=True)
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/scrape_settings', methods=['GET', 'POST'])
def manage_scrape_settings():
    try:
        with sqlite3.connect(DB_FILE) as conn:
            cursor = conn.cursor()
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
            # Migrate existing table to add max_followers if missing
            cursor.execute("PRAGMA table_info(scrape_settings)")
            columns = [col[1] for col in cursor.fetchall()]
            if 'max_followers' not in columns:
                logger.info("Migrating scrape_settings table to add max_followers column")
                cursor.execute("ALTER TABLE scrape_settings ADD COLUMN max_followers INTEGER")
                cursor.execute("UPDATE scrape_settings SET max_followers = 15000000 WHERE max_followers IS NULL")
            conn.commit()
            if request.method == 'POST':
                data = request.get_json()
                if not data:
                    logger.warning("POST /scrape_settings: No data provided")
                    return jsonify({'status': 'error', 'message': 'No data provided'}), 400
                logger.info(f"POST /scrape_settings: Received data: {data}")
                max_profiles = data.get('max_profiles', 100)
                min_followers = data.get('min_followers', 15)
                max_followers = data.get('max_followers', 15000000)
                last_post_days = data.get('last_post_days', 90)
                # Validate settings
                is_valid, error_message = validate_settings({
                    'max_profiles': max_profiles,
                    'min_followers': min_followers,
                    'max_followers': max_followers,
                    'last_post_days': last_post_days
                })
                if not is_valid:
                    logger.warning(f"POST /scrape_settings: Validation failed: {error_message}")
                    return jsonify({'status': 'error', 'message': error_message}), 400
                cursor.execute('''
                    INSERT OR REPLACE INTO scrape_settings (id, max_profiles, min_followers, max_followers, last_post_days, scrape_timestamp)
                    VALUES (1, ?, ?, ?, ?, ?)
                ''', (max_profiles, min_followers, max_followers, last_post_days,
                      datetime.now(timezone.utc).isoformat()))
                conn.commit()
                settings = {
                    'max_profiles': max_profiles,
                    'min_followers': min_followers,
                    'max_followers': max_followers,
                    'last_post_days': last_post_days
                }
                logger.info(f"POST /scrape_settings: Updated settings: {settings}")
                return jsonify({'status': 'success', 'message': 'Settings updated successfully', 'settings': settings})
            cursor.execute(
                'SELECT max_profiles, min_followers, max_followers, last_post_days FROM scrape_settings WHERE id = 1')
            settings = cursor.fetchone()
            if settings:
                result = {
                    'max_profiles': settings[0],
                    'min_followers': settings[1],
                    'max_followers': settings[2],
                    'last_post_days': settings[3]
                }
                logger.info(f"GET /scrape_settings: Retrieved settings: {result}")
                return jsonify({'status': 'success', 'settings': result})
            default_settings = {'max_profiles': 100, 'min_followers': 15, 'max_followers': 15000000, 'last_post_days': 90}
            logger.info(f"GET /scrape_settings: No settings found, returning defaults: {default_settings}")
            return jsonify({'status': 'success', 'settings': default_settings})
    except Exception as e:
        logger.error(f"Error managing scrape settings: {e}", exc_info=True)
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/scrape_settings/reset', methods=['POST'])
def reset_scrape_settings():
    try:
        default_settings = {
            'max_profiles': 100,
            'min_followers': 15,
            'max_followers': 15000000,
            'last_post_days': 90
        }
        with sqlite3.connect(DB_FILE) as conn:
            cursor = conn.cursor()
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
            # Migrate existing table to add max_followers if missing
            cursor.execute("PRAGMA table_info(scrape_settings)")
            columns = [col[1] for col in cursor.fetchall()]
            if 'max_followers' not in columns:
                logger.info("Migrating scrape_settings table to add max_followers column")
                cursor.execute("ALTER TABLE scrape_settings ADD COLUMN max_followers INTEGER")
                cursor.execute("UPDATE scrape_settings SET max_followers = 15000000 WHERE max_followers IS NULL")
            conn.commit()
            cursor.execute('''
                INSERT OR REPLACE INTO scrape_settings (id, max_profiles, min_followers, max_followers, last_post_days, scrape_timestamp)
                VALUES (1, ?, ?, ?, ?, ?)
            ''', (default_settings['max_profiles'], default_settings['min_followers'],
                  default_settings['max_followers'], default_settings['last_post_days'],
                  datetime.now(timezone.utc).isoformat()))
            conn.commit()
            logger.info("POST /scrape_settings/reset: Reset settings to defaults")
            return jsonify({'status': 'success', 'message': 'Settings reset to defaults', 'settings': default_settings})
    except Exception as e:
        logger.error(f"POST /scrape_settings/reset: Error resetting settings: {e}", exc_info=True)
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/scrape', methods=['POST'])
def scrape():
    try:
        data = request.get_json()
        if not data:
            logger.warning("POST /scrape: No data provided")
            return jsonify({'status': 'error', 'message': 'No data provided'}), 400
        logger.info(f"POST /scrape: Received data: {data}")
        max_profiles = data.get('max_profiles', 100)
        min_followers = data.get('min_followers', 15)
        max_followers = data.get('max_followers', 15000000)
        last_post_days = data.get('last_post_days', 90)
        scrape_posts = data.get('scrape_posts', True)
        max_posts_per_profile = data.get('max_posts_per_profile', 1)

        # Validate scrape parameters
        is_valid, error_message = validate_settings({
            'max_profiles': max_profiles,
            'min_followers': min_followers,
            'max_followers': max_followers,
            'last_post_days': last_post_days
        })
        if not is_valid:
            logger.warning(f"POST /scrape: Validation failed: {error_message}")
            return jsonify({'status': 'error', 'message': error_message}), 400

        with sqlite3.connect(DB_FILE) as conn:
            cursor = conn.cursor()
            cursor.execute('SELECT term, is_hashtag FROM search_terms')
            search_terms = [(row[0], bool(row[1])) for row in cursor.fetchall()]

        if not search_terms:
            logger.warning("POST /scrape: No search terms provided")
            return jsonify({'status': 'error', 'message': 'At least one search term is required'}), 400

        logger.info(f"POST /scrape: Starting scrape with search_terms={search_terms}, "
                    f"max_profiles={max_profiles}, min_followers={min_followers}, max_followers={max_followers}, "
                    f"last_post_days={last_post_days}, scrape_posts={scrape_posts}, max_posts_per_profile={max_posts_per_profile}")

        init_db()

        scrape_result = run_scrape_data_sync(
            search_terms=search_terms,
            max_profiles=max_profiles,
            min_followers=min_followers,
            max_followers=max_followers,
            last_post_days=last_post_days,
            scrape_posts=scrape_posts,
            max_posts_per_profile=max_posts_per_profile
        )

        if scrape_result.get('error'):
            logger.error(f"POST /scrape: Scrape failed with error: {scrape_result['error']}")
            return jsonify({'status': 'error', 'message': scrape_result['error']}), 500

        transformed_result = asyncio.run(transform_scrape_data_for_frontend(scrape_result))

        if 'status' in transformed_result and transformed_result['status'] == 'error':
            logger.error(f"POST /scrape: Transform failed with error: {transformed_result['message']}")
            return jsonify({'status': 'error', 'message': transformed_result['message']}), 500

        total_profiles = len(set(p['handle'] for p in transformed_result['profiles']))
        logger.info(
            f"POST /scrape: Scrape completed successfully. Stored {len(transformed_result['posts'])} posts and {total_profiles} profiles.")
        return jsonify({
            'status': 'success',
            'message': 'Scrape completed successfully',
            'posts': transformed_result['posts'],
            'profiles': transformed_result['profiles'],
            'search_terms': [{'term': term[0], 'is_hashtag': term[1]} for term in search_terms],
            'total_profiles_scraped': scrape_result['total_profiles_scraped']
        })

    except Exception as e:
        logger.error(f"POST /scrape: Exception occurred: {e}", exc_info=True)
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/export_csv', methods=['GET'])
def export_csv():
    try:
        with sqlite3.connect(DB_FILE) as conn:
            cursor = conn.cursor()
            cursor.execute('''
                SELECT p.name, p.handle, p.verified, p.followers, p.following, p.post_count, p.user_link, p.profile_photo_url,
                       p.bio_text, p.joined_date, po.text, po.timestamp, po.image_urls, po.local_image_paths, po.url, po.likes, po.retweets, po.comments
                FROM profiles p
                LEFT JOIN posts po ON p.id = po.profile_id
            ''')
            rows = cursor.fetchall()
            if not rows:
                logger.warning("GET /export_csv: No data to export")
                return jsonify({'status': 'error', 'message': 'No data to export'}), 404

            output = io.StringIO()
            output.write(
                'Name,Handle,Verified,Followers,Following,Post Count,User Link,Profile Photo URL,Bio Text,Joined Date,Post Text,Post Timestamp,Post Image URLs,Local Image Paths,Post URL,Likes,Retweets,Comments\n')

            for row in rows:
                formatted_row = []
                for i, item in enumerate(row):
                    if i in [12, 13] and item is not None:
                        try:
                            loaded_list = json.loads(item)
                            formatted_item = '; '.join(loaded_list)
                        except (json.JSONDecodeError, TypeError):
                            formatted_item = str(item)
                    else:
                        formatted_item = str(item)
                    formatted_row.append(f'"{formatted_item.replace('"', '""')}"')
                output.write(','.join(formatted_row) + '\n')

            output.seek(0)
            logger.info("GET /export_csv: Exported data to CSV")
            return send_file(
                io.BytesIO(output.getvalue().encode('utf-8')),
                mimetype='text/csv',
                as_attachment=True,
                download_name='scrape_data.csv'
            )
    except Exception as e:
        logger.error(f"GET /export_csv: Error exporting CSV: {e}", exc_info=True)
        return jsonify({'status': 'error', 'message': str(e)}), 500

if __name__ == '__main__':
    try:
        init_db()
        logger.info("Starting Flask server")
        app.run(debug=False, host='0.0.0.0', port=5000)
    except Exception as e:
        logger.error(f"Server crashed: {str(e)}", exc_info=True)
        raise