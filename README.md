# Jobby

A job-search tracker that runs entirely on your own computer. No account, no cloud service, no telemetry. It finds new openings from company job boards, tracks every application, and (optionally) uses an AI you choose to rate fit and help word resumes and cover letters.

Built with Python's standard library only (no packages to install) and one HTML page.

## What it does
- **Sweep** public job boards (Greenhouse, Ashby, Lever, Workday, plus Amazon and a few remote boards) for the job titles you choose, full-time, part-time or contract, and list each company's own openings.
- **Track** every role through your pipeline: notes, follow-ups, interview dates, company pages, stats.
- **Posting details**: city, remote/hybrid/days in office, pay range, read from the posting text.
- **Email scan** (optional, read-only IMAP): matches replies to your applications. Set up from the Email tab; works with providers that offer app passwords (Gmail, Yahoo, iCloud, Fastmail, AOL, GMX). Outlook.com and Hotmail are not supported because Microsoft ended password sign-in for IMAP. Select several suggestions with checkboxes to apply or dismiss them in bulk.
- **Experience database**: an append-only record of your real experience. Nothing is ever deleted or rewritten.
- **Match view**: highlights how well your experience matches each line of a job description, with no AI needed.
- **Resume and cover letter drafting** from your own facts, plus wording suggestions tuned for recruiters and applicant tracking systems. The AI is told never to invent anything, and numbers it adds are flagged.
- **Profiles**: several people (or searches) on one computer, each with a separate folder, optional PIN, and permanent delete.

## Install and start

### The easy way: download the app
Go to the [latest release](https://github.com/FSJ509/jobby/releases/latest) and download the file for your computer. You don't need to install Python or anything else.

**Windows** (`Jobby-Setup-….exe`)
1. Double-click the file you downloaded.
2. Windows may show **"Windows protected your PC"**, because Jobby is new and not yet known to Microsoft. Click **More info**, then **Run anyway**.
3. Click through the installer. It installs just for you, with no admin password. Jobby opens when it finishes. Next time, open it from the Start menu or the desktop shortcut.

**Mac** (`…-mac-arm64.dmg` for Macs with an Apple chip, most Macs from late 2020 on; `…-mac-intel.dmg` for older Macs. Not sure? Apple menu > About This Mac shows "Chip: Apple…" or "Processor: Intel…".)
1. Double-click the `.dmg`, then drag **Jobby** onto the **Applications** folder.
2. Open Jobby from Applications. The first time, macOS says it can't check Jobby for malware, because Jobby isn't registered with Apple. Click **Done** (or **Cancel**).
3. Open **System Settings > Privacy & Security**, scroll down to the message about Jobby, click **Open Anyway**, and enter your Mac password. (On macOS 14 or older you can instead right-click Jobby in Applications and choose **Open**.) You only do this once.

Jobby keeps your information in your own user folder, not inside the app, so updating or removing the app never deletes it:
- Windows: `%LOCALAPPDATA%\Jobby` (paste that into the File Explorer address bar)
- Mac: `~/Library/Application Support/Jobby` (in Finder, Go menu > Go to Folder, and paste it)

To update, download and install the new version over the old one. To uninstall: on Windows use Settings > Apps; on a Mac drag Jobby from Applications to the Trash. To remove your data too, delete the folder above.

### The other way: run it from the code
**1. Get Python 3.9 or newer** (free, from https://www.python.org/downloads/). On Windows, tick **Add python.exe to PATH** in the installer. On a Mac, open Terminal and type `python3 --version`; if Python is missing, macOS offers to install Apple's developer tools, or you can use the installer from python.org.

**2. Download Jobby.** On the GitHub page click **Code**, then **Download ZIP**, and unzip it somewhere you control, such as `Documents\Jobby`. Keep it out of OneDrive, Dropbox and other synced folders (see SECURITY.md).

**3. Start it.**
- **Windows:** double-click `start_jobby.bat`.
- **Mac or Linux:** open Terminal, go to the Jobby folder (`cd` and drag the folder into the window), and run `sh start_jobby.sh`. If no window opens by itself, copy the one-time link it prints into your browser.
- Or, anywhere: `python app.py` (or `python3 app.py`).

Jobby opens at `http://localhost:8765`: in its own app-style window on Windows when Edge or Chrome is installed, otherwise in your browser. Always open it this way: typing the address yourself, or opening it from another account on the computer, shows a page asking you to use the shortcut. Nothing is sent anywhere when it starts, and it does not search the web until you ask.

**4. First run, in this order:**
1. **Connect an AI** (a screen appears by itself). Choose **No AI connected** to skip it; most features work without one. You can change this later with the **AI … Set up** button.
2. **Knowledge** (left menu): click **Choose a file…** and pick your resume (PDF, Word `.docx`, `.txt` or `.md`), or paste the text. You see a preview with one row per job or section and the contact details removed. Untick anything that is not a true fact, and choose whether Jobby uses it as facts, as a writing sample, or both. Scanned PDFs (a picture of a page) and password-protected PDFs cannot be read; use a Word copy or paste the text.
3. **Search settings:** type the job titles you want (or pick a quick start), and choose full-time, part-time or contract.
4. **Companies** (left menu): Jobby starts you with about 40 well-known companies. Remove any you don't want, and add your own by name or careers-page link with **Add and check**. Big employers on Workday (Walmart, Target, Nvidia, Capital One and others) can be added by name; for any other Workday company, paste its careers link. The list marks any company Jobby can't read, with the reason.
5. **Find new jobs.** Or skip steps 3 to 5 and use **+ Add a job** to paste any link or posting.

## Stopping, updating, backing up, removing
- **Stop:** click **Quit Jobby** at the bottom of the left menu. Closing the window alone leaves Jobby running quietly in the background.
- **Update** (if you run it from the code): quit Jobby, then copy the new files over the old ones. Your `data`, `profiles`, `tailored` and `resume` folders, `profiles.json` and `sourcer-search/companies.txt` hold your information, so do not delete them. The download does not include `companies.txt`, so copying new files over never replaces your company list.
- **Back up:** quit Jobby and copy those same folders to a safe place.
- **Delete one profile:** profile button, then **Delete…** next to that profile. It asks you to type the name (and the PIN if there is one).
- **Erase the main profile's data but keep Jobby:** profile button, then **Erase all data…** next to the main profile. You type ERASE to confirm; Jobby overwrites and deletes what it stored (jobs, notes, experience, settings, company list, sweep results) and stops.
- **Erase everything / uninstall:** quit Jobby, then delete the whole Jobby folder (for the app, uninstall it and delete the data folder listed above). If you saved an email password, it is in Windows Credential Manager or the Mac Keychain under "Jobby email"; removing email in the Email tab deletes it. AI keys are there too, under "Jobby AI key"; **Delete key** on the AI screen removes one. If you set an AI key variable, remove it too (Windows: Start menu, "Edit environment variables for your account"). Deleted files may still exist in backups or synced folders, so see SECURITY.md.

## If something goes wrong
- **"Python is not installed"** or nothing opens: install Python as above, then run the start file again.
- **"Open Jobby from its shortcut" appears:** Jobby was restarted, or you opened its address directly. Start Jobby the normal way; if it is already running, that just opens a new window.
- **A different page or error appears at localhost:8765:** another program is using that port. Quit it, or quit and restart Jobby.
- **The AI "Test connection" fails:** the message says what it could not reach. For Ollama, make sure it is running and you have downloaded a model (`ollama pull <model>`).
- **Email test fails:** use an app password, not your normal one. Paste it in the Email tab and save again.
- **You forgot a profile PIN:** there is no recovery. The data is deliberately locked. To get rid of that profile, quit Jobby, delete its folder inside `profiles/`, start Jobby again and use **Delete…** on it (the PIN is no longer asked once the folder is gone).

## Choosing an AI
Pick how you want to connect on the first-run screen (button "AI: ... Set up" any time after):
- **Ollama** on your computer: free and private. Install from ollama.com, then `ollama pull <model>`. Suggested models by computer size are in `ai_models.json`; they are only suggestions.
- **An online AI with your own key:** Claude, ChatGPT, Gemini, OpenRouter, Mistral, Groq, DeepSeek, Grok, or any other service that gives you an "OpenAI compatible" address. Pick the service, paste your key and click **Connect**. Your text is sent to that company.
- **LM Studio, llama.cpp, Jan** or another AI app on your computer: private, no key needed.
- **Manual copy and paste**: Jobby writes the prompt, you paste it into any chat assistant and paste the answer back.

**The model menu** comes straight from the service you chose, so it always shows what that service offers now. Jobby checks once a day, and when you click **Refresh**. A discontinued model leaves the menu by itself, and if it was the one you use, Jobby says so and suggests another. **Choose which to show** hides models you never use.

**Your key** is kept in this computer's password store (Windows Credential Manager, the Mac Keychain, or the Linux Secret Service) and sent only to the service it belongs to. If you set up a key as an environment variable in an older Jobby, that still works.

"Test connection" sends one tiny made-up request (none of your data) and tells you in plain words whether it works. "Compare two models" runs the same task on two models side by side.

## Your search and region
- **What to look for** is set on the **Search settings** screen: job-title words to include, words to leave out, full-time / part-time / contract, and remote only. It applies to every part of the sweep.
- **Part-time and gig work:** company career pages mostly list salaried roles, and many listings do not say whether they are part-time. Jobby can filter on what listings say, but hourly shifts and gig work are mostly posted on sites it does not search (Indeed, Craigslist, local boards, apps). Find them there and use **+ Add a job** to track them.
- **Companies:** paste Greenhouse, Lever, Ashby or Workday careers links (or plain names for the first three) on the Companies page. Companies with their own custom careers site (for example Google) cannot be watched; use **+ Add a job** for those.
- An optional location filter (Washington-state remote/hybrid rules) is off by default. Turn it on with `"location_filter": {"enabled": true}` in `data/config.json`, and edit `WA_PLACES` in `locfilter.py` for your area.
- Automatic daily sweeps are off by default. To turn them on, set `"auto_sweep": true` in `data/config.json` (see `config.example.json`).
- Put your own never-say-this rules in `data/framing_rules.txt`.

## Privacy and safety (read this)
See `SECURITY.md`. In short: the server only answers requests from your own computer, everything is stored in files next to the app, nothing is sent anywhere unless you pick a cloud AI, paste into a chat, or run a sweep (which reads public job boards), and files are **not encrypted** on disk. Use separate Windows/Mac/Linux accounts, or full-disk encryption, if you share a computer.

## What has been tested
Jobby was built and used on one Windows PC, so please read this before relying on it.

**Tested:**
- The unit tests in `tests/` (profiles and PINs, secure delete, search settings, company and Workday link parsing). Run them yourself with the command under "Tests".
- Automated checks on Linux, with no internet connection and simulated job boards: the local-only guard (requests from other websites are refused), a clean install from a fresh copy, search settings, adding and removing companies, and the "Erase all data" flow.
- Everyday use on the author's Windows PC, including adding real companies on the Companies page.
- Every app build: the tests run on Windows, Mac and Linux, and each Windows and Mac app is started automatically to check that it opens and serves its page. The email password store is checked on Windows and Mac.

**Not tested, or only partly tested:**
- **Everyday use on a Mac or Linux.** The automated checks above pass there, but no person has used Jobby day to day on a Mac yet.
- **A full sweep across every source.** Job boards change their formats without warning, so a source can stop working. Jobby says which companies it could and could not read.
- **Workday links.** The link parser is tested, but only a few real Workday sites have been tried.
- **Email scan setup.** It follows each provider's published IMAP settings, but has not been tried with every provider listed above.
- **AI connections.** Ollama is the best tested. The online services are tested against stand-ins that follow the same rules, and each address is checked, but not every service has been tried with a real key.
- **Automatic daily sweeps** (`auto_sweep`, `run_daily.bat`).
- **Screen readers and keyboard-only use.** Some parts are likely not accessible yet.
- **Python 3.9 to 3.11.** Checked by a code scan for newer-only features, but only run on newer versions.

If something here does not work for you, that is useful to know. See below.

## Feedback and bugs
- **Something broke, or a feature would help?** Open an issue: on the GitHub page click **Issues**, then **New issue**.
- **A security problem?** Do not post it publicly. Use the Security tab, **Report a vulnerability** (see `SECURITY.md`).
- **Please keep personal information out of anything you post.** Do not paste your resume, email addresses, API keys, job notes or the contents of your `data` folder. Say which system you use (Windows, Mac or Linux), your Python version (`python --version`), and what you clicked before the problem. Copy the message on screen, nothing else.
- This is a one-person project. Replies may be slow, and it comes with no warranty (see `LICENSE`).

## Tests
- **Unit tests:** `python -m unittest discover -s tests`
- **Browser walkthrough:** a browser clicks through Jobby on a fresh install the way a person would (first run, search settings, a sweep, filters, steps, archive, adding jobs, resume import, match view, profiles, dark mode, phone size), using fake job boards so it never depends on the internet. Run it with `cd tests/e2e`, `npm install`, `npx playwright install chromium`, `node --test qa.test.js`. Screenshots of each step land in `tests/e2e/output/`.
- **Live job-site check:** `python tests/live_sources_check.py` asks each real job site Jobby reads (Greenhouse, Lever, Ashby, Workday, Amazon, Remote OK, Jobicy) for jobs and reports any whose format has changed.

All three run automatically on GitHub: the first two on every pull request, the live check every Monday morning. GitHub emails the repository owner when one fails.

## License
MIT. See `LICENSE`.
