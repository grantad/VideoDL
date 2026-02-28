/**
 * Transcript Explorer — App Logic
 * ================================
 * Handles search, course browsing, stats, and transcript viewing.
 */

// ─── State ───────────────────────────────────────────────
let currentTab = 'search';
let coursesLoaded = false;
let statsLoaded = false;

// ─── Tab Switching ───────────────────────────────────────
function switchTab(tab) {
    // Hide all tabs
    document.querySelectorAll('.tab-content').forEach(el => el.style.display = 'none');
    document.querySelectorAll('.nav-tab').forEach(el => el.classList.remove('active'));

    // Show selected tab
    document.getElementById(`tab-${tab}`).style.display = 'block';
    document.querySelector(`[data-tab="${tab}"]`).classList.add('active');
    currentTab = tab;

    // Lazy-load tab data
    if (tab === 'courses' && !coursesLoaded) loadCourses();
    if (tab === 'stats' && !statsLoaded) loadStats();
}

// ─── Search ──────────────────────────────────────────────
const searchInput = document.getElementById('searchInput');
const courseFilter = document.getElementById('courseFilter');

// Enter key triggers search
searchInput.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') performSearch();
});

function quickSearch(query) {
    searchInput.value = query;
    performSearch();
}

async function performSearch() {
    const query = searchInput.value.trim();
    if (!query) return;

    const courseValue = courseFilter.value;
    const resultsEl = document.getElementById('searchResults');

    // Hide suggestions
    document.getElementById('suggestedQueries').style.display = 'none';

    // Show loading
    resultsEl.innerHTML = `
    <div class="loading">
      <div class="spinner"></div>
      <span class="loading-text">Searching transcripts...</span>
    </div>
  `;

    try {
        const res = await fetch('/api/search', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                query,
                n_results: 10,
                course: courseValue,
            }),
        });
        const data = await res.json();
        renderResults(data.results, query);
    } catch (err) {
        resultsEl.innerHTML = `
      <div class="empty-state">
        <div class="empty-icon">⚠️</div>
        <div class="empty-title">Search Error</div>
        <div class="empty-text">${err.message}</div>
      </div>
    `;
    }
}

function renderResults(results, query) {
    const el = document.getElementById('searchResults');

    if (!results || results.length === 0) {
        el.innerHTML = `
      <div class="empty-state">
        <div class="empty-icon">🔍</div>
        <div class="empty-title">No results found</div>
        <div class="empty-text">Try a different search query or broaden your filters</div>
      </div>
    `;
        return;
    }

    let html = `
    <div class="results-header">
      <span class="results-count">Found <strong>${results.length}</strong> relevant transcript chunks</span>
    </div>
    <div class="results-grid">
  `;

    results.forEach((r, i) => {
        const relevanceClass = r.relevance >= 50 ? 'relevance-high'
            : r.relevance >= 30 ? 'relevance-medium'
                : 'relevance-low';

        // Highlight query terms in text
        const highlightedText = highlightTerms(r.text.substring(0, 400), query);
        const hasMore = r.text.length > 400;

        html += `
      <div class="result-card" style="animation-delay: ${i * 0.06}s" onclick="toggleExpand(this)">
        <div class="result-meta">
          <span class="result-relevance ${relevanceClass}">
            ${r.relevance >= 50 ? '🎯' : r.relevance >= 30 ? '✨' : '💡'} ${r.relevance}%
          </span>
          <span class="result-course">${r.course}</span>
          <span class="result-lesson">📖 ${r.lesson}</span>
          <span class="result-timestamp">⏱ ${r.timestamp_start} – ${r.timestamp_end}</span>
        </div>
        <div class="result-text">${highlightedText}${hasMore ? '…' : ''}</div>
        <div class="result-full-text" style="display:none">${highlightTerms(r.text, query)}</div>
        <div class="result-actions">
          <a class="action-btn yt-btn" href="${r.youtube_url}" target="_blank" onclick="event.stopPropagation()">
            ▶️ Watch on YouTube
          </a>
          <button class="action-btn" onclick="event.stopPropagation(); viewTranscript('${r.youtube_id}', '${escapeAttr(r.lesson)}')">
            📜 Full Transcript
          </button>
          <button class="action-btn" onclick="event.stopPropagation(); copyText(\`${escapeBacktick(r.text)}\`)">
            📋 Copy
          </button>
        </div>
      </div>
    `;
    });

    html += '</div>';
    el.innerHTML = html;
}

function toggleExpand(card) {
    const isExpanded = card.classList.contains('expanded');
    const resultText = card.querySelector('.result-text');
    const fullText = card.querySelector('.result-full-text');

    if (isExpanded) {
        card.classList.remove('expanded');
        resultText.innerHTML = resultText.dataset.preview || resultText.innerHTML;
    } else {
        card.classList.add('expanded');
        if (!resultText.dataset.preview) {
            resultText.dataset.preview = resultText.innerHTML;
        }
        resultText.innerHTML = fullText.innerHTML;
    }
}

function highlightTerms(text, query) {
    if (!query) return escapeHtml(text);

    const escaped = escapeHtml(text);
    const terms = query.toLowerCase().split(/\s+/).filter(t => t.length > 2);

    let result = escaped;
    terms.forEach(term => {
        const regex = new RegExp(`(${escapeRegex(term)})`, 'gi');
        result = result.replace(regex, '<mark>$1</mark>');
    });

    return result;
}

// ─── Courses ─────────────────────────────────────────────
async function loadCourses() {
    const el = document.getElementById('coursesList');
    el.innerHTML = `
    <div class="loading">
      <div class="spinner"></div>
      <span class="loading-text">Loading courses...</span>
    </div>
  `;

    try {
        const res = await fetch('/api/courses');
        const data = await res.json();
        renderCourses(data.courses);
        populateCourseFilter(data.courses);
        coursesLoaded = true;
    } catch (err) {
        el.innerHTML = `<div class="empty-state"><div class="empty-icon">⚠️</div><div class="empty-text">${err.message}</div></div>`;
    }
}

function renderCourses(courses) {
    const el = document.getElementById('coursesList');

    if (!courses || courses.length === 0) {
        el.innerHTML = `
      <div class="empty-state">
        <div class="empty-icon">📚</div>
        <div class="empty-title">No courses found</div>
        <div class="empty-text">Run ingest.py to populate the database</div>
      </div>
    `;
        return;
    }

    const icons = ['🚀', '⚡', '🎓', '💡', '🛠️', '🎯', '📡', '🧠'];

    let html = '';
    courses.forEach((course, i) => {
        const icon = icons[i % icons.length];
        const totalLessons = course.modules.reduce((sum, m) => sum + m.lessons.length, 0);

        html += `
      <div class="course-card" id="course-${i}">
        <div class="course-header" onclick="toggleCourse(${i})">
          <div class="course-icon">${icon}</div>
          <div class="course-info">
            <div class="course-title">${escapeHtml(course.title)}</div>
            <div class="course-meta">${totalLessons} lesson${totalLessons !== 1 ? 's' : ''} · ${course.chunk_count} chunks</div>
          </div>
          <span class="course-toggle">▼</span>
        </div>
        <div class="course-content">
    `;

        course.modules.forEach(mod => {
            html += `
        <div class="module-section">
          <div class="module-title">${escapeHtml(mod.title)}</div>
      `;

            mod.lessons.forEach(lesson => {
                html += `
          <div class="lesson-item" onclick="viewTranscript('${lesson.youtube_id}', '${escapeAttr(lesson.title)}')">
            <span class="lesson-dot"></span>
            <span class="lesson-title">${escapeHtml(lesson.title)}</span>
            <span class="lesson-chunks">${lesson.chunk_count} chunks</span>
            <a class="lesson-yt-btn" href="https://www.youtube.com/watch?v=${lesson.youtube_id}" target="_blank" onclick="event.stopPropagation()">▶️</a>
          </div>
        `;
            });

            html += '</div>';
        });

        html += '</div></div>';
    });

    el.innerHTML = html;
}

function toggleCourse(index) {
    const card = document.getElementById(`course-${index}`);
    card.classList.toggle('expanded');
}

function populateCourseFilter(courses) {
    const select = document.getElementById('courseFilter');
    // Don't re-add if already populated
    if (select.options.length > 1) return;

    courses.forEach(c => {
        const opt = document.createElement('option');
        opt.value = c.title;
        opt.textContent = c.title;
        select.appendChild(opt);
    });
}

// ─── Stats ───────────────────────────────────────────────
async function loadStats() {
    const el = document.getElementById('statsContent');
    el.innerHTML = `
    <div class="loading">
      <div class="spinner"></div>
      <span class="loading-text">Loading statistics...</span>
    </div>
  `;

    try {
        const res = await fetch('/api/stats');
        const data = await res.json();
        renderStats(data);
        statsLoaded = true;
    } catch (err) {
        el.innerHTML = `<div class="empty-state"><div class="empty-icon">⚠️</div><div class="empty-text">${err.message}</div></div>`;
    }
}

function renderStats(stats) {
    const el = document.getElementById('statsContent');

    const estimatedHours = Math.round(stats.total_words / 150 / 60); // ~150 wpm speaking rate

    el.innerHTML = `
    <div class="stats-grid">
      <div class="stat-card">
        <span class="stat-icon">📦</span>
        <div class="stat-value">${stats.total_chunks.toLocaleString()}</div>
        <div class="stat-label">Total Chunks</div>
      </div>
      <div class="stat-card">
        <span class="stat-icon">🎬</span>
        <div class="stat-value">${stats.total_videos}</div>
        <div class="stat-label">Videos Indexed</div>
      </div>
      <div class="stat-card">
        <span class="stat-icon">📖</span>
        <div class="stat-value">${stats.total_courses}</div>
        <div class="stat-label">Courses</div>
      </div>
      <div class="stat-card">
        <span class="stat-icon">📝</span>
        <div class="stat-value">${stats.total_lessons}</div>
        <div class="stat-label">Lessons</div>
      </div>
      <div class="stat-card">
        <span class="stat-icon">💬</span>
        <div class="stat-value">${(stats.total_words / 1000).toFixed(0)}k</div>
        <div class="stat-label">Words Indexed</div>
      </div>
      <div class="stat-card">
        <span class="stat-icon">⏱️</span>
        <div class="stat-value">~${estimatedHours}h</div>
        <div class="stat-label">Content (est.)</div>
      </div>
    </div>

    <h3 class="section-title" style="font-size:18px; margin-top:16px;">Indexed Courses</h3>
    <div style="display:flex; flex-wrap:wrap; gap:8px;">
      ${stats.courses.map(c => `
        <span style="
          padding: 6px 14px;
          background: var(--accent-primary-soft);
          color: var(--accent-primary);
          border-radius: var(--radius-full);
          border: 1px solid rgba(124,92,252,0.2);
          font-size: 13px;
          font-weight: 500;
        ">${escapeHtml(c)}</span>
      `).join('')}
    </div>
  `;
}

// ─── Transcript Modal ────────────────────────────────────
async function viewTranscript(youtubeId, lessonTitle) {
    const modal = document.getElementById('transcriptModal');
    const modalTitle = document.getElementById('modalTitle');
    const modalBody = document.getElementById('modalBody');

    modalTitle.textContent = lessonTitle || 'Full Transcript';
    modalBody.innerHTML = `
    <div class="loading">
      <div class="spinner"></div>
      <span class="loading-text">Loading transcript...</span>
    </div>
  `;

    modal.classList.add('active');
    document.body.style.overflow = 'hidden';

    try {
        const res = await fetch(`/api/transcript/${youtubeId}`);
        const data = await res.json();

        if (data.error) {
            modalBody.innerHTML = `<div class="empty-state"><div class="empty-icon">⚠️</div><div class="empty-text">${data.error}</div></div>`;
            return;
        }

        let html = `
      <div style="margin-bottom:16px; display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
        <span class="result-course">${escapeHtml(data.course)}</span>
        <span style="color:var(--text-tertiary); font-size:13px;">📖 ${escapeHtml(data.lesson)}</span>
        <a class="action-btn yt-btn" href="https://www.youtube.com/watch?v=${youtubeId}" target="_blank" style="margin-left:auto;">
          ▶️ Watch Video
        </a>
      </div>
    `;

        data.chunks.forEach(chunk => {
            html += `
        <div class="transcript-chunk">
          <div class="transcript-time">${chunk.timestamp_start} – ${chunk.timestamp_end}</div>
          <div class="transcript-text">${escapeHtml(chunk.text)}</div>
        </div>
      `;
        });

        modalBody.innerHTML = html;
    } catch (err) {
        modalBody.innerHTML = `<div class="empty-state"><div class="empty-icon">⚠️</div><div class="empty-text">${err.message}</div></div>`;
    }
}

function closeModal(event) {
    if (event && event.target !== event.currentTarget) return;
    document.getElementById('transcriptModal').classList.remove('active');
    document.body.style.overflow = '';
}

// Close modal on Escape
document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') closeModal();
});

// ─── Utility Functions ───────────────────────────────────
function escapeHtml(str) {
    if (!str) return '';
    const div = document.createElement('div');
    div.textContent = str;
    return div.innerHTML;
}

function escapeAttr(str) {
    return (str || '').replace(/'/g, "\\'").replace(/"/g, '&quot;');
}

function escapeBacktick(str) {
    return (str || '').replace(/`/g, '\\`').replace(/\$/g, '\\$');
}

function escapeRegex(str) {
    return str.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

function copyText(text) {
    navigator.clipboard.writeText(text).then(() => {
        showToast('📋 Copied to clipboard');
    }).catch(() => {
        showToast('⚠️ Could not copy');
    });
}

function showToast(message) {
    const toast = document.getElementById('toast');
    toast.textContent = message;
    toast.classList.add('visible');
    setTimeout(() => toast.classList.remove('visible'), 2500);
}

// ─── Init ────────────────────────────────────────────────
// Pre-load course filter data
fetch('/api/courses')
    .then(r => r.json())
    .then(data => populateCourseFilter(data.courses))
    .catch(() => { });
