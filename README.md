# Sport on TV

What sport is on today and which Australian channel is showing it, in Canberra time.

- Live site: https://sport-tv-48p.pages.dev/ (Cloudflare Pages, republishes on every push to `main`).
- `index.html` is the page.
- `data.json` holds the listings. The **Refresh listings** GitHub Actions workflow (`.github/workflows/refresh.yml`) runs `scripts/refresh.py` every morning at about 4:15am Canberra time, rebuilds `data.json` and pushes it.
- To refresh by hand: Actions tab → Refresh listings → Run workflow.
- If a source fails, the run still publishes what it could, then shows as failed (GitHub emails you) with the reason in the log.
