# Jobby

A job-search tracker that runs entirely on your own computer. No account, no cloud service, no telemetry. It finds new openings from company job boards, tracks every application, and (optionally) uses an AI you choose to rate fit and help word resumes and cover letters.

Built with Python's standard library only (no packages to install) and one HTML page.

## What it does
- **Sweep** public job boards (Greenhouse, Ashby, Lever) for roles matching your keywords and list each company's own openings.
- **Track** every role through your pipeline: notes, follow-ups, interview dates, company pages, stats.
- **Posting details**: city, remote/hybrid/days in office, pay range, read from the posting text.
- **Email scan** (optional, read-only IMAP): matches replies to your applications. Set up from the Email tab; works with providers that offer app passwords (Gmail, Yahoo, iCloud, Fastmail, AOL, GMX). Outlook.com and Hotmail are not supported because Microsoft ended password sign-in for IMAP. Select several suggestions with checkboxes to apply or dismiss them in bulk.
- **Experience database**: an append-only record of your real experience. Nothing is ever deleted or rewritten.
- **Match view**: highlights how well your experience matches each line of a job description, with no AI needed.
- **Resume and cover letter drafting** from your own facts, plus wording suggestions tuned for recruiters and applicant tracking systems. The AI is told never to invent anything, and numbers it adds are flagged.
- **Profiles**: several people (or searches) on one computer, each with a separate folder, optional PIN, and permanent delete.

## Quick start
1. Install Python 3.9 or newer.
2. Download this project and run `python app.py`. Your browser or an app window opens at `http://localhost:8765`.
3. On first run, a screen helps you connect an AI (or choose manual copy and paste). Most features work with no AI at all.
4. Put the companies you want to watch in `sourcer-search/companies.txt` and click **Run sweep**.

## Choosing an AI
Pick how you want to connect on the first-run screen (button "AI: ... Set up" any time after):
- **Ollama** on your computer: free and private. Install from ollama.com, then `ollama pull <model>`. Suggested models by computer size are in `ai_models.json`; they are only suggestions.
- **LM Studio, llama.cpp, Jan or any OpenAI-style server.** Local ones stay private; a cloud one sends your text to that company.
- **Anthropic** with your own key. Cloud.
- **Manual copy and paste**: Jobby writes the prompt, you paste it into any chat assistant and paste the answer back.

Jobby never asks for or stores an API key. You give it the name of an environment variable that holds the key. "Test connection" sends one tiny made-up request (none of your data) and tells you in plain words whether it works. "Compare two models" runs the same task on two models side by side.

## Your keywords and region
- The sweep's role keywords are near the top of `sourcer-search/sourcer_search.py` (`INCLUDE`, `EXCLUDE`). Edit them for the roles you want.
- An optional location filter (Washington-state remote/hybrid rules) is off by default. Turn it on with `"location_filter": {"enabled": true}` in `data/config.json`, and edit `WA_PLACES` in `locfilter.py` for your area.
- Put your own never-say-this rules in `data/framing_rules.txt`.

## Privacy and safety (read this)
See `SECURITY.md`. In short: the server only answers requests from your own computer, everything is stored in files next to the app, nothing is sent anywhere unless you pick a cloud AI or paste into a chat, and files are **not encrypted** on disk. Use separate Windows/Mac/Linux accounts, or full-disk encryption, if you share a computer.

## Tests
`python -m unittest discover -s tests`

## License
MIT. See `LICENSE`.
