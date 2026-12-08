# Renders title.html (beside this file) to assets/julefest-title.png at 1.5 px per unit (1680 x 765),
# with a transparent background, then shrinks it with pngquant (Homebrew) if it is there: about 94 KB,
# half what WebP gave. Needs Playwright's Chromium.
# Run from anywhere: python3.14 _source/pulebord/render-title.py
import asyncio, pathlib, subprocess
from playwright.async_api import async_playwright
HERE = pathlib.Path(__file__).resolve().parent
ASSETS = HERE.parent.parent / 'assets'
PNG = ASSETS / 'julefest-title.png'
async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch()
        pg = await b.new_page(viewport={'width': 1120, 'height': 510}, device_scale_factor=1.5)
        await pg.goto((HERE / 'title.html').as_uri())
        await pg.wait_for_selector('body[data-ready]', timeout=20000)
        await pg.wait_for_timeout(300)
        await pg.screenshot(path=str(PNG), omit_background=True)
        await b.close()
asyncio.run(main())
subprocess.run(['/opt/homebrew/bin/pngquant' if pathlib.Path('/opt/homebrew/bin/pngquant').exists() else 'true',
                '--force', '--skip-if-larger', '--quality', '85-98', '--output', str(PNG), str(PNG)])
print(PNG.name, PNG.stat().st_size // 1024, 'KB')
