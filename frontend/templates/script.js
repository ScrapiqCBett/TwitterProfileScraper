// Constants
const API_BASE_URL = 'http://127.0.0.1:5000';
const API_ENDPOINTS = {
    SEARCH_TERMS: `${API_BASE_URL}/search_terms`,
    KEYWORDS: `${API_BASE_URL}/keywords`,
    HASHTAGS: `${API_BASE_URL}/hashtags`,
    SCRAPE: `${API_BASE_URL}/scrape`,
    SCRAPE_SETTINGS: `${API_BASE_URL}/scrape_settings`,
    SCRAPE_SETTINGS_RESET: `${API_BASE_URL}/scrape_settings/reset`,
    DOWNLOAD: `${API_BASE_URL}/export_csv`
};

const DEFAULT_SETTINGS = {
    max_profiles: 100,
    min_followers: 15,
    max_followers: 15000000,
    last_post_days: 90,
};

const TOAST_DURATION = 5000;

// Global Data Storage
let searchTerms = [];
let scrapeSettings = { ...DEFAULT_SETTINGS };
let scrapedData = { posts: [], profiles: [] };

// Initialize on Page Load
document.addEventListener('DOMContentLoaded', () => {
    console.log('DOMContentLoaded: Initializing page');
    setupDarkMode();
    loadFilters();
    loadScrapeSettings();
    updateDateTime();
    // Initial toggle state for filter sections to be open
    document.querySelectorAll('.filter-section .filter-header').forEach(header => {
        const content = header.nextElementSibling;
        const icon = header.querySelector('.toggle-icon');
        content.style.display = 'block';
        icon.style.transform = 'rotate(0deg)';
        header.setAttribute('aria-expanded', 'true');
    });
    // Debug: Verify Add Hashtag button exists
    const addHashtagButton = document.querySelector('button[onclick="addHashtag()"]');
    if (addHashtagButton) {
        console.log('Add Hashtag button found');
        addHashtagButton.addEventListener('click', () => console.log('Add Hashtag button clicked'));
    } else {
        console.error('Add Hashtag button not found in DOM');
    }
});

/**
 * Setup dark mode toggle and load saved preference
 */
function setupDarkMode() {
    const darkModeToggle = document.querySelector('.dark-mode-toggle');
    const body = document.body;
    const isDarkMode = localStorage.getItem('darkMode') === 'true';

    if (isDarkMode) {
        body.classList.add('dark-mode');
        darkModeToggle.innerHTML = '<i class="fas fa-sun"></i>';
        darkModeToggle.setAttribute('aria-label', 'Toggle light mode');
    } else {
        darkModeToggle.innerHTML = '<i class="fas fa-moon"></i>';
        darkModeToggle.setAttribute('aria-label', 'Toggle dark mode');
    }

    darkModeToggle.addEventListener('click', () => {
        body.classList.toggle('dark-mode');
        const isDarkModeNow = body.classList.contains('dark-mode');
        darkModeToggle.innerHTML = isDarkModeNow ? '<i class="fas fa-sun"></i>' : '<i class="fas fa-moon"></i>';
        darkModeToggle.setAttribute('aria-label', isDarkModeNow ? 'Toggle light mode' : 'Toggle dark mode');
        localStorage.setItem('darkMode', isDarkModeNow);
    });
}

/**
 * Update date and time display
 */
function updateDateTime() {
    const now = new Date();
    const options = {
        timeZone: 'Africa/Nairobi',
        weekday: 'long',
        year: 'numeric',
        month: 'long',
        day: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
        hour12: true
    };
    const dateTimeString = `Today's date and time is ${now.toLocaleString('en-US', options)}`;
    document.getElementById('date-time').textContent = dateTimeString;
}

/**
 * Toggles the visibility of filter content sections
 */
function toggleFilterSection(headerElement) {
    const content = headerElement.nextElementSibling;
    const icon = headerElement.querySelector('.toggle-icon');
    if (content.style.display === 'none') {
        content.style.display = 'block';
        icon.style.transform = 'rotate(0deg)';
        headerElement.setAttribute('aria-expanded', 'true');
    } else {
        content.style.display = 'none';
        icon.style.transform = 'rotate(-90deg)';
        headerElement.setAttribute('aria-expanded', 'false');
    }
}

/**
 * Load search terms from backend
 */
async function loadFilters() {
    await fetchSearchTerms();
}

/**
 * Fetch unified search terms (keywords and hashtags)
 */
async function fetchSearchTerms() {
    try {
        console.log('Fetching search terms from', API_ENDPOINTS.SEARCH_TERMS);
        const response = await fetch(API_ENDPOINTS.SEARCH_TERMS, { method: 'GET' });
        if (!response.ok) throw new Error(`HTTP error! status: ${response.status}`);
        const data = await response.json();
        if (data.status === 'success') {
            searchTerms = data.search_terms || [];
            console.log('Search terms fetched:', searchTerms);
            renderSearchTerms();
        } else {
            throw new Error(data.message || 'Failed to fetch search terms');
        }
    } catch (error) {
        console.error('Error fetching search terms:', error);
        showToast('Failed to load search terms. Check server status.', 'error');
    }
}

/**
 * Render unified search terms
 */
function renderSearchTerms() {
    const listDiv = document.getElementById('search-term-cards');
    listDiv.innerHTML = '';
    if (searchTerms.length === 0) {
        listDiv.innerHTML = '<div class="no-results">No search terms added yet.</div>';
        return;
    }
    searchTerms.forEach(({ term, is_hashtag }) => {
        const item = document.createElement('div');
        item.className = 'filter-card';
        item.innerHTML = `<span>${term}</span>`;
        const deleteBtn = document.createElement('button');
        deleteBtn.className = 'delete-btn';
        deleteBtn.innerHTML = '<i class="fas fa-times"></i>';
        deleteBtn.title = `Remove ${term}`;
        deleteBtn.onclick = (e) => {
            e.stopPropagation();
            if (is_hashtag) {
                deleteHashtag(term, item);
            } else {
                deleteKeyword(term, item);
            }
        };
        item.appendChild(deleteBtn);
        listDiv.appendChild(item);
    });
}

/**
 * Add keyword
 */
async function addKeyword() {
    const input = document.getElementById('keyword-input');
    const keyword = input.value.trim().toLowerCase();
    if (!keyword) {
        showToast('Please enter a keyword.', 'error');
        return;
    }
    if (keyword.startsWith('#')) {
        showToast('Keywords cannot start with "#". Use the hashtag button for hashtags.', 'error');
        return;
    }
    if (searchTerms.some(item => item.term === keyword)) {
        showToast('Keyword already exists.', 'info');
        return;
    }
    try {
        console.log('Adding keyword:', keyword);
        const response = await fetch(API_ENDPOINTS.KEYWORDS, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ keyword: keyword })
        });
        const data = await response.json();
        console.log('Add keyword response:', data);
        if (response.ok) {
            showToast(data.message || 'Keyword added successfully', 'success');
            input.value = '';
            fetchSearchTerms();
        } else {
            showToast(`Error adding keyword: ${data.message || 'Unknown error'}`, 'error');
        }
    } catch (error) {
        console.error('Error adding keyword:', error);
        showToast('Failed to add keyword. Check server status.', 'error');
    }
}

/**
 * Delete keyword
 */
async function deleteKeyword(keyword, element) {
    if (!confirm(`Are you sure you want to delete '${keyword}'?`)) return;
    element.classList.add('removing');
    element.addEventListener('animationend', async () => {
        try {
            console.log('Deleting keyword:', keyword);
            const response = await fetch(`${API_BASE_URL}/delete_keyword/${encodeURIComponent(keyword)}`, {
                method: 'DELETE',
                headers: { 'Content-Type': 'application/json' }
            });
            const data = await response.json();
            console.log('Delete keyword response:', data);
            if (response.ok) {
                showToast(data.message || 'Keyword deleted successfully', 'success');
                fetchSearchTerms();
            } else {
                showToast(`Error deleting keyword: ${data.message || 'Unknown error'}`, 'error');
                element.classList.remove('removing');
            }
        } catch (error) {
            console.error('Error deleting keyword:', error);
            showToast('Failed to delete keyword. Check server status.', 'error');
            element.classList.remove('removing');
        }
    }, { once: true });
}

/**
 * Clear all keywords
 */
async function clearAllKeywords() {
    if (!confirm('Are you sure you want to clear all keywords? This cannot be undone.')) return;
    try {
        console.log('Clearing all keywords');
        const response = await fetch(API_ENDPOINTS.KEYWORDS, {
            method: 'DELETE',
            headers: { 'Content-Type': 'application/json' }
        });
        const data = await response.json();
        console.log('Clear keywords response:', data);
        if (response.ok) {
            showToast(data.message || 'All keywords cleared successfully', 'success');
            fetchSearchTerms();
        } else {
            showToast(`Error clearing keywords: ${data.message || 'Unknown error'}`, 'error');
        }
    } catch (error) {
        console.error('Error clearing keywords:', error);
        showToast('Failed to clear keywords. Check server status.', 'error');
    }
}

/**
 * Add hashtag
 */
async function addHashtag() {
    console.log('addHashtag function triggered');
    const input = document.getElementById('keyword-input');
    if (!input) {
        console.error('keyword-input element not found');
        showToast('Input field not found. Check HTML.', 'error');
        return;
    }
    const hashtag = input.value.trim().toLowerCase();
    if (!hashtag) {
        console.warn('Empty hashtag input');
        showToast('Please enter a hashtag.', 'error');
        return;
    }
    if (!hashtag.startsWith('#')) {
        console.warn('Invalid hashtag: must start with "#"', hashtag);
        showToast('Hashtag must start with "#".', 'error');
        return;
    }
    if (hashtag.length < 2) {
        console.warn('Invalid hashtag: too short', hashtag);
        showToast('Hashtag must have at least one character after "#".', 'error');
        return;
    }
    if (searchTerms.some(item => item.term === hashtag)) {
        console.warn('Hashtag already exists:', hashtag);
        showToast('Hashtag already exists.', 'info');
        return;
    }
    try {
        console.log('Sending POST /hashtags for:', hashtag);
        const response = await fetch(API_ENDPOINTS.HASHTAGS, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ hashtag: hashtag })
        });
        const data = await response.json();
        console.log('Add hashtag response:', data);
        if (response.ok) {
            showToast(data.message || 'Hashtag added successfully', 'success');
            input.value = '';
            fetchSearchTerms();
        } else {
            console.error('Error adding hashtag:', data.message);
            showToast(`Error adding hashtag: ${data.message || 'Unknown error'}`, 'error');
        }
    } catch (error) {
        console.error('Network error adding hashtag:', error);
        showToast('Failed to add hashtag. Check server status or network.', 'error');
    }
}

/**
 * Delete hashtag
 */
async function deleteHashtag(hashtag, element) {
    if (!confirm(`Are you sure you want to delete '${hashtag}'?`)) return;
    element.classList.add('removing');
    element.addEventListener('animationend', async () => {
        try {
            console.log('Deleting hashtag:', hashtag);
            const response = await fetch(`${API_BASE_URL}/delete_hashtag/${encodeURIComponent(hashtag)}`, {
                method: 'DELETE',
                headers: { 'Content-Type': 'application/json' }
            });
            const data = await response.json();
            console.log('Delete hashtag response:', data);
            if (response.ok) {
                showToast(data.message || 'Hashtag deleted successfully', 'success');
                fetchSearchTerms();
            } else {
                showToast(`Error deleting hashtag: ${data.message || 'Unknown error'}`, 'error');
                element.classList.remove('removing');
            }
        } catch (error) {
            console.error('Error deleting hashtag:', error);
            showToast('Failed to delete hashtag. Check server status.', 'error');
            element.classList.remove('removing');
        }
    }, { once: true });
}

/**
 * Clear all hashtags
 */
async function clearAllHashtags() {
    if (!confirm('Are you sure you want to clear all hashtags? This cannot be undone.')) return;
    try {
        console.log('Clearing all hashtags');
        const response = await fetch(API_ENDPOINTS.HASHTAGS, {
            method: 'DELETE',
            headers: { 'Content-Type': 'application/json' }
        });
        const data = await response.json();
        console.log('Clear hashtags response:', data);
        if (response.ok) {
            showToast(data.message || 'All hashtags cleared successfully', 'success');
            fetchSearchTerms();
        } else {
            showToast(`Error clearing hashtags: ${data.message || 'Unknown error'}`, 'error');
        }
    } catch (error) {
        console.error('Error clearing hashtags:', error);
        showToast('Failed to clear hashtags. Check server status.', 'error');
    }
}

/**
 * Load scrape settings
 */
async function loadScrapeSettings() {
    try {
        console.log('Fetching scrape settings');
        const response = await fetch(API_ENDPOINTS.SCRAPE_SETTINGS, { method: 'GET' });
        if (!response.ok) throw new Error(`HTTP error! status: ${response.status}`);
        const data = await response.json();
        if (data.status === 'success') {
            scrapeSettings = { ...DEFAULT_SETTINGS, ...(data.settings || data) };
            document.getElementById('max-profiles-to-scrape').value = scrapeSettings.max_profiles;
            document.getElementById('min-follower-count').value = scrapeSettings.min_followers;
            document.getElementById('max-follower-count').value = scrapeSettings.max_followers || '';
            document.getElementById('last-post-days').value = scrapeSettings.last_post_days;
            console.log('Scrape settings loaded:', scrapeSettings);
        } else {
            throw new Error(data.message || 'Failed to fetch scrape settings');
        }
    } catch (error) {
        console.error('Error loading scrape settings:', error);
        showToast('Failed to load scrape settings. Using defaults.', 'info');
        document.getElementById('max-profiles-to-scrape').value = DEFAULT_SETTINGS.max_profiles;
        document.getElementById('min-follower-count').value = DEFAULT_SETTINGS.min_followers;
        document.getElementById('max-follower-count').value = '';
        document.getElementById('last-post-days').value = DEFAULT_SETTINGS.last_post_days;
    }
}

/**
 * Save scrape settings
 */
async function setScrapeSettings() {
    const maxProfiles = parseInt(document.getElementById('max-profiles-to-scrape').value, 10);
    const minFollowers = parseInt(document.getElementById('min-follower-count').value, 10);
    const maxFollowersInput = document.getElementById('max-follower-count').value;
    const maxFollowers = maxFollowersInput ? parseInt(maxFollowersInput, 10) : null;
    const lastPostDays = parseInt(document.getElementById('last-post-days').value, 10);

    console.log('Input values:', { maxProfiles, minFollowers, maxFollowers, lastPostDays });

    // Validation
    if (isNaN(maxProfiles) || maxProfiles < 1) {
        showToast('Max profiles must be a number greater than 0.', 'error');
        console.error('Validation failed: maxProfiles is invalid');
        return;
    }
    if (isNaN(minFollowers) || minFollowers < 0) {
        showToast('Min follower count must be a number equal to or greater than 0.', 'error');
        console.error('Validation failed: minFollowers is invalid');
        return;
    }
    if (maxFollowers !== null && (isNaN(maxFollowers) || maxFollowers < 0)) {
        showToast('Max follower count must be a number equal to or greater than 0, or left empty.', 'error');
        console.error('Validation failed: maxFollowers is invalid');
        return;
    }
    if (maxFollowers !== null && maxFollowers < minFollowers) {
        showToast('Max follower count cannot be less than min follower count.', 'error');
        console.error('Validation failed: maxFollowers < minFollowers');
        return;
    }
    if (isNaN(lastPostDays) || lastPostDays < 1) {
        showToast('Last post days must be a number greater than 0.', 'error');
        console.error('Validation failed: lastPostDays is invalid');
        return;
    }

    const newSettings = {
        max_profiles: maxProfiles,
        min_followers: minFollowers,
        max_followers: maxFollowers,
        last_post_days: lastPostDays,
    };

    console.log('Sending POST /scrape_settings with:', newSettings);

    try {
        const response = await fetch(API_ENDPOINTS.SCRAPE_SETTINGS, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(newSettings)
        });
        console.log('Response status:', response.status);
        const data = await response.json();
        console.log('Response data:', data);
        if (response.ok) {
            showToast(data.message || 'Scrape settings saved successfully', 'success');
            scrapeSettings = newSettings;
        } else {
            console.error('Error response:', data);
            showToast(`Error saving settings: ${data.message || 'Unknown error'}`, 'error');
        }
    } catch (error) {
        console.error('Network or fetch error:', error);
        showToast(`Failed to save settings: ${error.message}`, 'error');
    }
}

/**
 * Reset scrape settings
 */
async function resetScrapeSettings() {
    if (!confirm('Are you sure you want to reset all scrape settings to default?')) return;
    try {
        console.log('Resetting scrape settings');
        const response = await fetch(API_ENDPOINTS.SCRAPE_SETTINGS_RESET, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' }
        });
        const data = await response.json();
        console.log('Reset settings response:', data);
        if (response.ok) {
            showToast(data.message || 'Scrape settings reset to default.', 'success');
            loadScrapeSettings();
        } else {
            showToast(`Error resetting settings: ${data.message || 'Unknown error'}`, 'error');
        }
    } catch (error) {
        console.error('Error resetting scrape settings:', error);
        showToast('Failed to reset settings. Check server status.', 'error');
    }
}

/**
 * Run full scrape
 */
async function runFullScrape() {
    if (searchTerms.length === 0) {
        showToast('Please add at least one search term before running a full scrape.', 'info');
        return;
    }
    await runScrape({});
}

/**
 * Run scrape
 */
async function runScrape(options = {}) {
    const resultsSection = document.getElementById('results-section');
    const resultsContainer = document.getElementById('results-container');
    const downloadButton = document.getElementById('download-button');
    const resultsCountDiv = document.getElementById('results-count');

    resultsContainer.innerHTML = '';
    resultsSection.style.display = 'none';
    downloadButton.disabled = true;
    resultsCountDiv.textContent = '0 posts, 0 profiles';

    showToast('Scraping initiated... This may take a while.', 'info');
    displayLoading(resultsContainer);

    try {
        const payload = {
            max_profiles: scrapeSettings.max_profiles,
            min_followers: scrapeSettings.min_followers,
            max_followers: scrapeSettings.max_followers,
            last_post_days: scrapeSettings.last_post_days,
            scrape_posts: true,
            max_posts_per_profile: 1
        };

        console.log('Starting scrape with payload:', payload);
        const response = await fetch(API_ENDPOINTS.SCRAPE, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        });

        resultsContainer.innerHTML = '';
        const data = await response.json();
        console.log('Scrape response:', data);

        if (response.ok) {
            scrapedData = {
                posts: data.posts || [],
                profiles: data.profiles || [],
                search_terms: data.search_terms || []
            };
            showToast(data.message || 'Scraping completed successfully!', 'success');
            displayScrapedResults();
            downloadButton.disabled = false;
        } else {
            showToast(`Scraping error: ${data.message || 'Unknown error'}`, 'error');
            resultsContainer.innerHTML = `<div class="no-results error">Scraping failed: ${data.message || 'Unknown error'}</div>`;
        }
    } catch (error) {
        console.error('Error during scrape operation:', error);
        resultsContainer.innerHTML = '';
        showToast('Network error or server unavailable. Failed to scrape.', 'error');
        resultsContainer.innerHTML = '<div class="no-results error">Failed to connect to backend. Please ensure the server is running.</div>';
    } finally {
        resultsSection.style.display = 'block';
    }
}

/**
 * Display scraped results
 */
function displayScrapedResults() {
    const resultsContainer = document.getElementById('results-container');
    const profilesResults = document.getElementById('profiles-results');
    const resultsCountDiv = document.getElementById('results-count');

    resultsContainer.innerHTML = '';
    profilesResults.innerHTML = '';

    resultsCountDiv.textContent =
        `${scrapedData.posts.length} posts, ` +
        `${scrapedData.profiles.length} profiles`;

    if (scrapedData.posts.length > 0) {
        const postsTitle = document.createElement('h3');
        postsTitle.className = 'results-subtitle';
        postsTitle.textContent = 'Scraped Posts';
        resultsContainer.appendChild(postsTitle);

        scrapedData.posts.forEach(post => {
            const postDiv = document.createElement('div');
            postDiv.className = 'post';
            postDiv.innerHTML = `
                <div class="post-header">
                    <img src="${post.profile_photo_url || 'https://via.placeholder.com/48'}" class="user-avatar" alt="${post.handle}'s avatar">
                    <div class="user-info">
                        <p class="username"><a href="${post.user_link}" target="_blank" rel="noopener noreferrer">${post.handle}</a></p>
                        <p class="user-stats">Followers: ${post.followers} | Following: ${post.following}</p>
                    </div>
                </div>
                <p class="post-text">${post.text}</p>
                ${post.image_urls && post.image_urls.length > 0 ? `
                    <div class="post-images">
                        ${post.image_urls.map(img => `<img src="${img}" class="post-image" alt="Post image">`).join('')}
                    </div>
                ` : ''}
                <a href="${post.url}" target="_blank" rel="noopener noreferrer" class="post-link">View Post</a>
            `;
            resultsContainer.appendChild(postDiv);
        });
    } else {
        resultsContainer.innerHTML += '<div class="no-results">No posts found for the current query.</div>';
    }

    if (scrapedData.profiles.length > 0) {
        const table = createProfileTable(scrapedData.profiles, 'Scraped Profiles');
        profilesResults.appendChild(table);
    } else {
        profilesResults.innerHTML += '<div class="no-results">No profiles found.</div>';
    }
}

/**
 * Create profile table
 */
function createProfileTable(profiles, title) {
    const tableContainer = document.createElement('div');
    const tableTitle = document.createElement('h3');
    tableTitle.className = 'results-subtitle';
    tableTitle.textContent = title;
    tableContainer.appendChild(tableTitle);

    const table = document.createElement('table');
    table.className = 'profiles-table';
    table.innerHTML = `
        <thead>
            <tr>
                <th>Username</th>
                <th>Followers</th>
                <th>Following</th>
                <th>Posts</th>
                <th>Joined</th>
                <th>Bio</th>
            </tr>
        </thead>
        <tbody></tbody>
    `;
    const tbody = table.querySelector('tbody');
    profiles.forEach(profile => {
        const row = tbody.insertRow();
        row.innerHTML = `
            <td><a href="${profile.user_link}" target="_blank" rel="noopener noreferrer">${profile.handle}</a></td>
            <td>${profile.followers}</td>
            <td>${profile.following}</td>
            <td>${profile.post_count}</td>
            <td>${profile.joined_date || 'N/A'}</td>
            <td>${profile.bio_text || 'N/A'}</td>
        `;
    });
    tableContainer.appendChild(table);
    return tableContainer;
}

/**
 * Download results
 */
async function downloadResults() {
    showToast('Preparing download...', 'info');
    try {
        console.log('Downloading results');
        const response = await fetch(API_ENDPOINTS.DOWNLOAD, {
            method: 'GET',
            headers: { 'Accept': 'text/csv' }
        });

        if (!response.ok) {
            throw new Error(`HTTP error! status: ${response.status}`);
        }

        const blob = await response.blob();
        const url = window.URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.style.display = 'none';
        a.href = url;
        a.download = 'scrape_data.csv';
        document.body.appendChild(a);
        a.click();
        window.URL.revokeObjectURL(url);
        showToast('Download started successfully!', 'success');
    } catch (error) {
        console.error('Error downloading results:', error);
        showToast('Failed to download results. Please try again or check server logs.', 'error');
    }
}

/**
 * Show toast notification
 */
function showToast(message, type = 'info') {
    console.log(`Showing toast: ${message} (${type})`);
    const existingToast = document.querySelector('.toast');
    if (existingToast) {
        existingToast.remove();
    }

    const toast = document.createElement('div');
    toast.className = `toast ${type}`;
    toast.innerHTML = `
        <span>${message}</span>
        <button class="close-toast" onclick="this.closest('.toast').remove()">×</button>
    `;
    document.body.appendChild(toast);

    setTimeout(() => {
        toast.classList.add('hide');
        toast.addEventListener('transitionend', () => toast.remove());
    }, TOAST_DURATION);
}

/**
 * Display loading indicator
 */
function displayLoading(container) {
    container.innerHTML = `
        <div class="loading">
            <div class="spinner"></div>
            <span>Loading... Please wait.</span>
        </div>
    `;
    document.getElementById('results-section').style.display = 'block';
}