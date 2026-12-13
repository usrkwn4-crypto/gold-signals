# Gold signals in the cloud: setup (about 15 minutes, free)

GitHub runs the bot every hour (Mon-Fri, plus Sunday 23:17 UTC when gold reopens) and Telegram
sends the alerts to your phone. Your PC can be off.

## 1. Create your Telegram bot (3 min)
1. In Telegram, search **@BotFather** (blue tick) and open it.
2. Send `/newbot`. Pick a name (e.g. `My Gold Signals`), then a username ending in `bot`
   (e.g. `mygold_signals_bot`).
3. BotFather replies with a **token** like `7123456789:AAH...`. Copy it. **Never share it or put it in
   a file** — it only goes into GitHub Secrets (step 4).
4. Tap the link BotFather gives to open your new bot, press **Start**, and send it `hi`.

## 2. Find your chat ID (1 min)
Open this address in your browser, with your token pasted in place of `<TOKEN>`:

    https://api.telegram.org/bot<TOKEN>/getUpdates

Find `"chat":{"id":123456789` — that number is your **chat ID**.
(If you see `"result":[]`, send your bot another message and refresh.)

## 3. Create the GitHub repository and upload (5 min)
1. Sign up / log in at github.com.
2. Top right **+** → **New repository** → name `gold-signals` → choose **Private** → **Create repository**.
3. Click **uploading an existing file**. Drag **everything inside this folder** (not the folder itself)
   into the page → **Commit changes**.
4. Check the file list shows a **`.github`** folder. Some browsers skip it because its name starts with
   a dot. If it's missing: **Add file → Create new file**, type the name
   `.github/workflows/signals.yml`, paste the contents of that file from this folder, **Commit changes**.
   (You don't need to upload SETUP.md.)

## 4. Add the two secrets (2 min)
Repository **Settings → Secrets and variables → Actions → New repository secret**, twice:

| Name | Secret |
|---|---|
| `TELEGRAM_BOT_TOKEN` | the token from step 1 |
| `TELEGRAM_CHAT_ID` | the number from step 2 |

**Alerts to several people or a group:** put all chat IDs in `TELEGRAM_CHAT_ID`, separated by commas, e.g. `111111111,222222222,-1003333333`.
Each person must first open your bot and press **Start** (a bot can't message someone who never wrote to it).
For a group: add the bot to the group, send a message there, then open `https://api.telegram.org/bot<TOKEN>/getUpdates` — group IDs start with `-`.

## 5. Test it (2 min)
1. **Actions** tab. If GitHub asks, click **I understand my workflows, go ahead and enable them**.
2. Click **Gold signals** on the left → **Run workflow** → tick **Only send a test alert** → **Run workflow**.
3. Within ~1 minute your phone gets **"XAUUSD test alert"**. 🎉
4. Run it once more **without** the tick. It should finish green (✓) and add a commit
   "bot: update state". That's the bot's memory.

Done. From now on it runs by itself. You'll also get one **"🟢 bot is running"** message each trading
day after 07:00 UTC, and a **⚠️ warning** if data fails 3 hours in a row.

## 6. Dashboard website with GitHub Pages (5 min)
Every hourly run also rebuilds the **dashboard** (setups with entry/SL/TP, open signal, signal history,
macro, COT, news) and the **live chart**, and publishes them at
`https://<your-github-name>.github.io/gold-signals/` (chart: `.../gold-signals/chart.html`).

**First, a choice. GitHub Pages is free only for public repositories:**
- **Keep the repo private:** needs **GitHub Pro** ($4/month, *Settings → Billing and plans*). Pro also raises
  the Actions allowance to 3,000 min/month, which this needs (bot + website ≈ 1,300-2,000 min/month).
- **Or make the repo public** (*Settings → General → Danger Zone → Change visibility*): free, with unlimited
  Actions minutes, but anyone can see your code, settings and the bot's signal log. Your Telegram token and
  chat ID stay hidden in Secrets either way.

**Either way, the website itself is public**: anyone with the link can open it. It isn't listed anywhere,
but don't post the link if you want to keep your signals to yourself.

**Steps**
1. Upload the new files from this folder: `dashboard.py`, `chart.py`, and `.github/workflows/signals.yml`
   (**Add file → Upload files**, drag them in, **Commit changes**). For the workflow file, open
   `.github/workflows/signals.yml` on GitHub → pencil icon → select all → paste the new contents → **Commit changes**.
2. **Settings → Pages** → under *Build and deployment*, set **Source** to **GitHub Actions**. (Nothing else to fill in.)
3. **Actions → Gold signals → Run workflow** (no tick) → **Run workflow**. When both jobs (*check* and *pages*)
   are green, click the **pages** job: the website link is shown there, and on **Settings → Pages**.
4. Open the link on your phone and add it to your home screen.

The website refreshes every hour on weekdays (and whenever you upload changed files). On weekends it shows
Friday's close. The live chart streams prices in your browser whenever you open it.

If the *pages* job fails with "Get Pages site failed" or "not found", step 2 wasn't saved: set Source to
**GitHub Actions** and run the workflow again.

## Changing settings
Open `config.py` on GitHub → pencil icon → edit (e.g. `SIGNAL_EQUITY = 5_000` for your account size)
→ **Commit changes**. The next hourly run uses it.

## Good to know
- GitHub's schedule can start **5-20 min late** and occasionally skips a run when GitHub is busy.
  Alerts usually arrive 15-35 min after the hourly candle closes.
- Free private-repo allowance is 2,000 minutes/month; the bot alone uses roughly 500-800,
  bot + website roughly 1,300-2,000 (see step 6).
- To pause: **Actions → Gold signals → ⋯ → Disable workflow**.
- If you also run `signals.py` on your PC, both will alert — that's fine, but they track separately.
