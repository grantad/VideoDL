"""
Skool Classroom Video Scraper
=============================
Uses Playwright to navigate the authenticated Skool classroom and extract
YouTube video IDs from each lesson page.

Usage:
    1. First run: `uv run python scrape_videos.py --login`  (opens browser for manual login)
    2. Subsequent runs: `uv run python scrape_videos.py`     (uses saved auth state)

Output: video_manifest.json
"""

import asyncio
import json
import re
import sys
from pathlib import Path

from playwright.async_api import async_playwright, Browser, Page

GROUP_SLUG = "startupempire"
BASE_URL = "https://www.skool.com"
CLASSROOM_URL = f"{BASE_URL}/{GROUP_SLUG}/classroom"
AUTH_STATE_FILE = Path(__file__).parent / "auth_state.json"
MANIFEST_FILE = Path(__file__).parent / "video_manifest.json"

# Regex patterns for YouTube video IDs
YOUTUBE_PATTERNS = [
    r'youtube\.com/embed/([a-zA-Z0-9_-]{11})',
    r'youtube\.com/watch\?v=([a-zA-Z0-9_-]{11})',
    r'youtu\.be/([a-zA-Z0-9_-]{11})',
    r'"videoId"\s*:\s*"([a-zA-Z0-9_-]{11})"',
]


def extract_youtube_ids(html: str) -> list[str]:
    """Extract unique YouTube video IDs from HTML content."""
    ids = set()
    for pattern in YOUTUBE_PATTERNS:
        for match in re.finditer(pattern, html):
            ids.add(match.group(1))
    return list(ids)


async def save_auth_state(page: Page):
    """Save the browser's authentication state for reuse."""
    storage = await page.context.storage_state()
    AUTH_STATE_FILE.write_text(json.dumps(storage, indent=2))
    print(f"✅ Auth state saved to {AUTH_STATE_FILE}")


async def login_flow(browser: Browser):
    """Open browser for manual login, then save auth state."""
    context = await browser.new_context()
    page = await context.new_page()
    await page.goto(f"{BASE_URL}/login")

    print("\n🔐 Please log in to Skool in the browser window...")
    print("   After logging in, navigate to the classroom page.")
    print("   Press Enter here once you're on the classroom page.\n")

    input("Press Enter when ready...")
    await save_auth_state(page)
    await context.close()


async def get_courses(page: Page) -> list[dict]:
    """Extract course list from __NEXT_DATA__ on the classroom page."""
    await page.goto(CLASSROOM_URL, wait_until="networkidle")
    await page.wait_for_timeout(2000)

    courses_data = await page.evaluate("""() => {
        const nextData = document.getElementById('__NEXT_DATA__');
        if (!nextData) return [];
        const data = JSON.parse(nextData.textContent);
        const courses = data.props?.pageProps?.allCourses || [];
        return courses.map(c => ({
            id: c.id,
            slug: c.name,
            title: c.metadata?.title || 'Untitled',
            hasAccess: c.metadata?.hasAccess || 0,
            numModules: c.metadata?.numModules || 0
        }));
    }""")
    return courses_data


async def get_modules_and_lessons(page: Page, course_slug: str) -> list[dict]:
    """Navigate to a course page and extract modules + lessons from the page."""
    course_url = f"{CLASSROOM_URL}/{course_slug}"
    await page.goto(course_url, wait_until="networkidle")
    await page.wait_for_timeout(2000)

    # Try extracting from __NEXT_DATA__ first
    data = await page.evaluate("""() => {
        const nextData = document.getElementById('__NEXT_DATA__');
        if (!nextData) return null;
        const data = JSON.parse(nextData.textContent);
        return data.props?.pageProps || null;
    }""")

    if not data:
        return []

    # The page data should contain module info for the specific course
    # Try to extract from the hydrated state
    modules = await page.evaluate("""() => {
        const nextData = document.getElementById('__NEXT_DATA__');
        if (!nextData) return [];
        const data = JSON.parse(nextData.textContent);
        const pp = data.props?.pageProps || {};

        // Look for modules in various possible locations
        const allModules = pp.allModules || pp.modules || [];
        return allModules.map(m => ({
            id: m.id,
            title: m.metadata?.title || 'Untitled Module',
            lessons: (m.lessons || []).map(l => ({
                id: l.id,
                title: l.metadata?.title || 'Untitled Lesson',
                slug: l.name || l.id
            }))
        }));
    }""")

    return modules


async def get_lesson_youtube_ids(page: Page, course_slug: str, module_id: str, lesson_slug: str) -> list[str]:
    """Navigate to a specific lesson and extract YouTube IDs from the HTML."""
    lesson_url = f"{CLASSROOM_URL}/{course_slug}?md={module_id}&le={lesson_slug}"
    try:
        await page.goto(lesson_url, wait_until="networkidle", timeout=15000)
        await page.wait_for_timeout(3000)  # Wait for video player to load

        html = await page.content()
        youtube_ids = extract_youtube_ids(html)

        # Also check for YouTube links in text content
        text_content = await page.evaluate("() => document.body.innerText")
        text_ids = extract_youtube_ids(text_content)
        youtube_ids.extend(text_ids)

        return list(set(youtube_ids))
    except Exception as e:
        print(f"  ⚠️  Error loading lesson: {e}")
        return []


async def scrape_classroom():
    """Main scraping flow."""
    async with async_playwright() as p:
        # Check for login mode
        if "--login" in sys.argv:
            browser = await p.chromium.launch(headless=False)
            await login_flow(browser)
            await browser.close()
            print("\n✅ Login complete! Run again without --login to scrape.")
            return

        # Check for saved auth state
        if not AUTH_STATE_FILE.exists():
            print("❌ No auth state found. Run with --login first:")
            print("   uv run python scrape_videos.py --login")
            return

        auth_state = json.loads(AUTH_STATE_FILE.read_text())
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(storage_state=auth_state)
        page = await context.new_page()

        manifest = []

        # Step 1: Get all courses
        print("📚 Fetching course list...")
        courses = await get_courses(page)
        print(f"   Found {len(courses)} courses\n")

        for course in courses:
            if not course.get("hasAccess"):
                print(f"🔒 Skipping locked course: {course['title']}")
                continue

            print(f"📖 Processing: {course['title']}")

            # Step 2: Get modules and lessons
            modules = await get_modules_and_lessons(page, course["slug"])

            if not modules:
                # If modules aren't in __NEXT_DATA__, try clicking through the DOM
                print(f"   ⚠️  No module data found in page data, trying DOM extraction...")
                # Fallback: extract lesson URLs directly from the page
                lessons_from_dom = await page.evaluate("""() => {
                    const items = document.querySelectorAll('[class*="lesson"], [class*="Lesson"], a[href*="le="]');
                    return Array.from(items).map(el => ({
                        title: el.textContent?.trim() || 'Unknown',
                        href: el.href || el.closest('a')?.href || ''
                    })).filter(l => l.href);
                }""")
                if lessons_from_dom:
                    modules = [{"id": "unknown", "title": "Module", "lessons": []}]
                    for ldom in lessons_from_dom:
                        # Parse lesson slug from URL
                        le_match = re.search(r'le=([^&]+)', ldom.get("href", ""))
                        if le_match:
                            modules[0]["lessons"].append({
                                "id": le_match.group(1),
                                "title": ldom["title"],
                                "slug": le_match.group(1)
                            })

            for module in modules:
                print(f"   📁 Module: {module['title']} ({len(module.get('lessons', []))} lessons)")

                for lesson in module.get("lessons", []):
                    youtube_ids = await get_lesson_youtube_ids(
                        page, course["slug"], module["id"], lesson["slug"]
                    )
                    if youtube_ids:
                        entry = {
                            "course": course["title"],
                            "course_slug": course["slug"],
                            "module": module["title"],
                            "lesson": lesson["title"],
                            "lesson_slug": lesson["slug"],
                            "youtube_ids": youtube_ids,
                        }
                        manifest.append(entry)
                        print(f"      ✅ {lesson['title']}: {youtube_ids}")
                    else:
                        print(f"      ⏭️  {lesson['title']}: No YouTube video found")

        # Save manifest
        MANIFEST_FILE.write_text(json.dumps(manifest, indent=2))
        print(f"\n📋 Manifest saved to {MANIFEST_FILE}")
        print(f"   Total lessons with videos: {len(manifest)}")
        print(f"   Total unique YouTube IDs: {len(set(yt for entry in manifest for yt in entry['youtube_ids']))}")

        await context.close()
        await browser.close()


if __name__ == "__main__":
    asyncio.run(scrape_classroom())
