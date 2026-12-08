# Renders og-card.html (beside this file) to assets/julefest-og.jpg, the 1200 x 630 link preview, and
# prints the ?v= to put on og:image in julefest.html, julebord.html and pulebord.html (the first 8 of
# its SHA-1). Then refresh Meta's cache in the Sharing Debugger ("Scrape Again" for /julefest and /julebord).
# Needs Playwright's Chromium and the network (Google Fonts). Run: python3.14 _source/pulebord/render-og.py
import asyncio, hashlib, pathlib
from playwright.async_api import async_playwright
HERE = pathlib.Path(__file__).resolve().parent
JPG = HERE.parent.parent / 'assets' / 'julefest-og.jpg'
async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch()
        pg = await b.new_page(viewport={'width': 1200, 'height': 630})
        await pg.goto((HERE / 'og-card.html').as_uri())
        await pg.wait_for_selector('body[data-ready]', timeout=20000)
        await pg.wait_for_timeout(400)
        await pg.screenshot(path=str(JPG), type='jpeg', quality=88)
        await b.close()
asyncio.run(main())
print(JPG.name, JPG.stat().st_size // 1024, 'KB, ?v=' + hashlib.sha1(JPG.read_bytes()).hexdigest()[:8])
