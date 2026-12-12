# Company Data Pipeline (Scraping + Airflow + MongoDB + API)

**Language: Python only**

## Objective
Build an end-to-end data pipeline that:

1. **scrapes** 100 company profiles from **ZaubaCorp** (<https://www.zaubacorp.com/>),
2. **stores the raw data** in MongoDB,
3. **cleans and transforms** it into a second collection,
4. runs all of the above as an **Airflow DAG**, and
5. serves the cleaned data through a small **API**.

```
                 Airflow DAG: company_data_pipeline
  ┌────────┐    ┌──────────┐    ┌───────┐    ┌──────────────┐
  │ scrape │ -> │ save_raw │ -> │ clean │ -> │ save_cleaned │
  └────────┘    └──────────┘    └───────┘    └──────────────┘
                     │                              │
                     ▼                              ▼
              companies_raw                 companies_cleaned  <──  API  POST /company
```

---

## What to build

### 1. Scrape 100 company profiles
Pick **any 100 companies** on ZaubaCorp (e.g. from its listing/search pages) and scrape each company's profile page.

For each company, extract:

- CIN
- Company Name
- Company Status
- ROC
- Registration Number
- Company Category
- Company Sub Category
- Class of Company
- Date of Incorporation
- Authorized Capital
- Paid-up Capital
- any other relevant details you find useful

**Mandatory fields:** CIN, Company Name, Date of Incorporation and Company Status.

**Scrape respectfully.** This is a public website run by someone else.
- Check its `robots.txt` and stay within it.
- Keep it slow: **at most 1 request per second**, with a clear `User-Agent`.
- Retry failed requests a few times with a backoff, and don't retry forever.
- **Do not** bypass protections (no CAPTCHA solvers, no proxy rotation to dodge blocks).
  If you get blocked, slow down. If you still can't get 100 profiles, scrape as many as you can and
  **explain what happened** in your README. An honest partial result is better than a faked one.
- **Never invent or hand-type data.** Every record must come from a real page you scraped.

### 2. Store the raw data
Save the scraped data, **as it appears on the page**, into MongoDB collection **`companies_raw`**.

### 3. Clean and transform
Clean and normalise the raw data, then save it into collection **`companies_cleaned`**. For example:
- remove extra spaces
- normalise key names
- convert dates to one standard format
- convert numbers (capital amounts) into real numbers
- remove duplicates, based on CIN

### 4. Orchestrate with Airflow
All the steps above must run through **one Airflow DAG**:
**scrape → save raw → clean → save cleaned**

- The DAG must run **end to end** without manual steps.
- Each step is its **own task** (clear separation).
- Logs must be **visible and meaningful** (e.g. "scraped 100 pages, 3 retries, 0 failures", "removed 2 duplicate CINs").
- Preferred: Airflow with **Docker Compose**. Other setups are fine if you document them clearly.

### 5. API to fetch cleaned data
A Python API (**FastAPI** recommended, **Flask** acceptable) that takes a CIN and returns the
matching record from `companies_cleaned` as proper JSON, and handles "CIN not found" properly.

---

## Required interface (must match exactly)

We check every submission **automatically** against this interface, then a person reviews it.
If yours is different (names, port, fields), our checks fail even if your logic is right.

### Running
- **One command** brings everything up, ideally `docker compose up -d` from the repo root
  (Airflow + MongoDB + API). If you don't use Docker for something, give the exact commands in your README.
- **MongoDB** reachable from the host at `mongodb://localhost:27017` (no auth).
  Database name from env `MONGO_DB`, default **`company_data`**.
- **Airflow UI** at `http://localhost:8080`. Write the login in your README.
- **API** at `http://localhost:8000`.

### Airflow DAG
- `dag_id` = **`company_data_pipeline`**
- It contains these four tasks, in this order:
  **`scrape`** → **`save_raw`** → **`clean`** → **`save_cleaned`**
  (you may add more tasks around them if you want)
- Running the DAG **twice** must not create duplicates in `companies_cleaned`.

### Collection `companies_raw`
One document per scraped company page. Keep the values **as they were on the page** (that's the point of "raw").
Every document must also have:

| Field | Meaning |
|---|---|
| `source_url` | the page you scraped |
| `scraped_at` | when you scraped it (UTC) |

### Collection `companies_cleaned`
One document per company, **unique `cin`**. Field names are `snake_case`. Use these names:

| Field | Type | Example |
|---|---|---|
| `cin` | string, uppercase, 21 chars | `"U12345KA2015PTC012345"` |
| `company_name` | string | `"Example Technologies Private Limited"` |
| `company_status` | string | `"Active"` |
| `date_of_incorporation` | string `YYYY-MM-DD` | `"2015-08-19"` |
| `roc` | string | `"RoC-Bangalore"` |
| `registration_number` | string | `"012345"` |
| `company_category` | string | `"Company limited by Shares"` |
| `company_sub_category` | string | `"Non-govt company"` |
| `class_of_company` | string | `"Private"` |
| `authorized_capital` | number (INR) | `1000000` |
| `paid_up_capital` | number (INR) | `100000` |

- The first four are **mandatory** in every document. The rest are included when the page has them.
- Extra fields are welcome (also `snake_case`).
- Text values have no leading, trailing or double spaces.
- Amounts are **numbers**, not text like `"₹ 10,00,000"`.

### API: `POST /company`
Request body:
```json
{"cin": "U12345KA2015PTC012345"}
```
| Case | Status | Body |
|---|---|---|
| CIN found | `200` | the record from `companies_cleaned` as JSON (same field names as above) |
| Valid CIN format, but not in the database | `404` | `{"error": "<message>"}` |
| Missing, empty or badly formatted CIN, or not JSON | `400` or `422` | JSON error message |

- Lowercase input or extra spaces (e.g. `" u12345ka2015ptc012345 "`) should still find the record.
- Never crash with a `500` on bad input.

---

## Deliverables (mandatory)

### 1. Code on GitHub
The complete project in your repo (see "How to submit" below).

### 2. README.md
Your repo's `README.md` must include:
- Project overview
- Architecture / workflow explanation
- Setup instructions (step by step)
- How to run the Airflow DAG
- How to verify the data in the database
- How to run the API
- Example API request and response
- Assumptions and limitations

### 3. Screenshots
Put screenshots in a **`screenshots/`** folder at the repo root, showing:
- the Airflow DAG view
- a successful DAG run and its logs
- the MongoDB collections with stored data
- an API response example (Postman or curl)

---

## Bonus (optional)
- Retry logic in scraping
- Pagination handling
- Rate limiting / respectful scraping
- Duplicate CIN handling
- Fully dockerized setup (Airflow + DB + API)
- Basic unit tests (e.g. for the cleaning functions: they shouldn't need the website or a database)
- Clean code structure and modular design

## How we evaluate
- Correctness and completeness of the scraped data
- Airflow pipeline design and clarity
- Code quality and maintainability
- Cleaning and transformation quality
- API correctness and error handling
- Documentation clarity and how easy it is to set up

---

## How to submit

### 1. Follow the required interface exactly
Every submission is first checked **automatically**, then reviewed by a person.
Follow the **"Required interface"** section above exactly. If a name, command, port or
field is different, the automatic check fails even if your logic is correct.

We will run your project from a fresh clone using your README. Test that yourself before submitting:
clone your repo into a new folder, follow your own README and check that it works.

### 2. Git and GitHub (mandatory)
- Create a **public** GitHub repo for this task, named **`<your-full-name>-zintlr-company-pipeline`**
  (lowercase, words joined with `-`), e.g. `riya-sharma-zintlr-company-pipeline`.
- Commit as you go. We **read your commit history**: small commits with clear messages are better than one big "final" commit.
- Do the work on a **feature branch** and open a **Pull Request** into `main`. Write a proper PR description:
  what you did, how to run it and what you would improve with more time. **Do not merge it yourself.**
- **Never commit passwords, tokens or `.env` files with secrets.**
- **To submit:** email your recruiter the **link to your GitHub repo** and the **link to your Pull Request**.
  Don't send a zip; we'll review the code directly on GitHub.
- **Don't push anything after the deadline.** We review the last commit made before the deadline.

### 3. AI coding tools are allowed (and encouraged)
Use Claude, Cursor, Copilot, ChatGPT or anything else you like.
But **you must understand every line you submit.** In the follow-up call we'll ask you to explain and change your code live.

Add a short `AI_USAGE.md` to your repo:
- Which tools you used and for what
- One thing the AI got **wrong** or you had to correct, and how you noticed

### 4. Ask questions
If something is unclear, email your recruiter. Asking a good question is a plus, not a minus.
If you can't get an answer in time, **write down your assumption** in your README and move on.

### 5. Follow-up call (~20 min)
If shortlisted, you'll walk us through your solution, and we'll ask you to make a small change live.

## What we look for (in order)
1. **It works** end to end and handles the bad cases, not just the happy path
2. **You understand it**: you can explain why, not just what
3. **Clean, readable code** with sensible structure and names
4. **Tests** for the important parts
5. **Clear communication**: README, PR description, commit messages

You do **not** need to finish everything to be shortlisted. A smaller, solid and well-explained
solution beats a big, half-working one. If you run out of time, list what's left in the PR description.

## Questions to answer in your README
Answer in 3–5 lines each:
1. What happens if the DAG is run twice, or the `scrape` task fails halfway? How did you make the pipeline safe to re-run?
2. The website changes its page layout tomorrow. How would you find out, and what in your code breaks?
3. We need **1 million** companies instead of 100. What would you change (scraping, storage, Airflow)?

**Suggested time:** 3–4 days.
