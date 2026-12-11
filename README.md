# Mr.Query

Upload up to three CSVs and optional documentation. Review the draft glossary, approve table relationships, then ask questions. The assistant retrieves relevant glossary entries, runs read-only SQL, and checks whether the result addresses the question. It shows the answer with the query, result rows, and recorded steps.

[Open Mr.Query on Cloud Run](https://mr-query-git-248198644776.us-east1.run.app/)

## Run locally

```sh
uv sync --locked --group demo --python 3.13
gcloud auth application-default login
export GOOGLE_CLOUD_PROJECT=your-project-id
uv run --locked --group demo python prepare_demo_data.py all
uv run --locked uvicorn app:app --host 127.0.0.1 --port 8080
```

Open [http://127.0.0.1:8080](http://127.0.0.1:8080). The Google Cloud project needs access to Gemini 3.5 Flash-Lite and Gemini Embedding. For local runs, the app saves workspaces in `.workspaces/`. Run the demo preparation command with `taxi`, `retail`, or `collisions` to prepare them individually. The demo files are generated, not tracked in Git.

For your own data, optionally enter a workspace name, then drag CSVs into the drop zone or select **Browse files**. Each file can be up to 5 MiB and have up to 40 columns. Add optional UTF-8 `.txt` or `.md` files in **Documentation files** and expand **Paste additional notes** to include any extra definitions. Select **Review uploaded data** to see upload progress, then workspace setup while the app reads the tables and Gemini drafts the glossary. The glossary draft sends headers, types, a few sample values, and the provided notes to Gemini. Editable glossary entries say whether they were provided or inferred. Mark a reviewed description as confirmed and explicitly enable any relationship you want to use.

## Three grader tasks

Start these tasks in the deployed app. Enter each quoted prompt in **Your question** and click **Ask**. Between demos, choose **Workspace options → Start new and delete saved session** to return to the upload page. This deletes that workspace and its conversation. [Open Mr.Query](https://mr-query-git-248198644776.us-east1.run.app/)

### 1. Taxi join and monthly totals

1. Under **NYC Yellow Taxi (2025)**, click **Use this dataset**. Check **Allow this relationship** for `trips.PULocationID` and `zones.LocationID`, then click **Create assistant**.
2. Ask “Which five Queens pickup zones had the most trips in the 2025 sample?” Expect JFK Airport **1,152**, LaGuardia Airport **673**, East Elmhurst **88**, Long Island City/Hunters Point **52**, and Astoria **49**. Open **SQL** under the answer to see the join.
3. Ask “Show recorded taxi trip totals by month in 2025. Which month had the most trips?” Expect 12 months from `taxi_monthly`, with **May** highest at **4,591,821**.
4. Ask “Do cash riders tip less than card riders in this dataset?” The assistant should explain that cash tips are missing from the recorded tip field.

### 2. Retail follow-up after reopening

1. Under **UCI Online Retail II (Dec 2010–Nov 2011)**, click **Use this dataset**. Leave **Include in glossary** checked for the supplied cancellation definition, then click **Create assistant**.
2. Ask “How many distinct non-canceled invoices are in the sample for November 2011?” Expect **123**. Open **Retrieved glossary entries** to see the cancellation rule used by the assistant.
3. Close the browser, reopen the same profile at the same app URL, and click **Resume last session**. The earlier answer should reappear. Ask “What about France only?” Expect **2**, with the November date and cancellation rule carried over.
4. Ask “For the overall sample across all countries, show non-canceled invoice counts by month for all 12 months.” Expect 12 monthly rows, including **60** in December 2010 and **123** in November 2011.

### 3. Collisions from a manual upload

1. Under **NYC Motor Vehicle Collisions (2023)**, click **Download example files (ZIP)** and extract the archive. Enter any workspace name. Drag `crashes.csv` and `vehicles.csv` into the CSV drop zone, leave documentation blank, and click **Review uploaded data**. Expect upload progress followed by the workspace review and drafted glossary.
2. Paste `glossary.txt` into **Additional definitions**. Check **Allow this relationship** for `crashes.collision_id` and `vehicles.collision_id`. If the pair is missing, click **Add a relationship**, choose those columns, and leave **Allow this relationship** checked. Click **Create assistant**. On the question screen, **Try a question** offers four sample prompts for the uploaded Collisions tables. Select one to fill **Your question**.
3. Ask “For each month in 2023, count sampled crashes with at least two recorded vehicle slots. Return one row per month.” Expect 12 rows, including **581** in January, **757** in May, and **619** in December. Open **SQL** to see how the query counts slots per collision before counting qualifying crashes.
4. **Advanced SQL check.** Ask “For each month of 2023, which borough had the most sampled crashes with at least two recorded vehicle slots? Count each crash once. Exclude blank or missing boroughs and break ties alphabetically by borough. Return one row per month with the month, borough, qualifying crash count, and how many of those crashes had at least one person injured.” Expect 12 rows. **January** should show Brooklyn with **124** qualifying crashes, **44** with injuries. **May** should show Brooklyn with **166** qualifying crashes, **77** with injuries. **December** should show Queens with **137** qualifying crashes, **58** with injuries. Open **SQL** to see how the query counts slots per collision, joins the qualifying crashes, aggregates by month and borough, and ranks boroughs within each month. Open **Run steps** and look for **Result verification** beginning with **Passed**. If Mr.Query corrected the SQL, the steps also show the mismatch and the second attempt.

## Query verification

Mr.Query checks that generated SQL reads workspace tables and that any tables queried together are connected by approved relationships. It executes the query in read-only DuckDB, then a separate Gemini verifier compares the question, conversation context, glossary, SQL, and result preview. It checks the requested metric, filters, join logic, and grouping. [database.py](database.py#L101), [agents.py](agents.py#L218)

A passing result goes to the writer for a summary. A mismatch gives the Query Agent feedback for one retry within the two-attempt limit. An ambiguous request gets a clarification question. If the result remains unverified or the verifier is unavailable, the app explains the issue and withholds the table. Open **Run steps** to see the verifier's verdict. An independent DuckDB query provided the expected results for all 12 months of the advanced Collisions task. [agents.py](agents.py#L342), [models.py](models.py#L85)

In a test with two qualifying crashes, the first SQL query joined back to vehicle slot rows and counted some crashes more than once. The verifier flagged the duplication, and the Query Agent generated a corrected query that passed with a count of **2**.

## Class concepts

Mr.Query implements ten concepts across five groups in the class menu.

### Tools and Harnesses

- **Structured output.** `Gemini.generate` gives Gemini a Pydantic JSON schema and validates the response as a workspace draft, query plan, verification verdict, or result summary. [agents.py](agents.py#L51), [models.py](models.py#L50)
- **Guardrails.** `validate_sql` checks for a single query over workspace tables and requires the referenced tables to be connected by approved relationships. `run_sql` uses a read-only DuckDB connection with external access disabled and caps execution time and preview size. [database.py](database.py#L101)
- **Human-in-the-loop approval.** The review screen lets the user edit or exclude glossary entries and explicitly allow suggested joins. **Create assistant** submits those decisions before the workspace can answer questions. [static/app.js](static/app.js#L418), [app.py](app.py#L209)
- **RunContext / State.** The `Workspace` object carries the schema, glossary, approved joins, and draft or ready status through setup and querying. The question endpoint checks that state before it runs the query agent. [models.py](models.py#L32), [app.py](app.py#L244)

### RAG

- **Semantic RAG.** `CreationAgent.edit_glossary` embeds glossary text when the user approves or edits it. `QueryAgent.retrieve` embeds the search query and passes up to eight glossary entries ranked by cosine similarity to the SQL planner. [agents.py](agents.py#L165), [agents.py](agents.py#L246)

### Text2SQL

- **Text2SQL.** `QueryAgent.answer` plans DuckDB SQL from a natural-language question, the schema, approved relationships, and retrieved definitions. The app validates and runs the query and displays the SQL and verified result rows. [agents.py](agents.py#L263), [database.py](database.py#L148), [static/app.js](static/app.js#L636)
- **Permissions on your data access.** The API requires the workspace key to open, edit, query, or delete a workspace. The server hashes that key to look up the workspace and opens the corresponding DuckDB snapshot. [app.py](app.py#L85), [app.py](app.py#L199), [storage.py](storage.py#L32)

### Multi-Agent

- **Generator/Critic pattern.** `QueryAgent` generates SQL and `ResultVerifier` reviews the executed query and its result against the question. The verifier returns a structured `pass`, `retry`, or `clarify` verdict. Its feedback can send a rejected query back to the generator for one correction. [agents.py](agents.py#L218), [agents.py](agents.py#L342), [models.py](models.py#L85)

### Memory and Context

- **Memory across sessions.** The browser saves the resume key. Cloud Storage keeps the workspace's data and glossary, and Firestore stores completed turns. Resuming restores the saved answers and lets the agent use them for follow-ups. [static/app.js](static/app.js#L17), [storage.py](storage.py#L105), [app.py](app.py#L199)
- **Context trimming or truncation.** The SQL planner receives up to five recent turns, with each prior answer capped at 700 characters and each prior SQL query at 1,600 characters. [app.py](app.py#L244), [agents.py](agents.py#L263)

## Cloud Run deployment

The `mr-query-git` service runs in `us-east1`. A Cloud Build trigger builds the [Dockerfile](Dockerfile) and deploys updates when commits are pushed to GitHub `main`.

Store the prepared demo CSVs in a private demo bucket under `trends/<demo>/<file>`, mirroring the files in `demo_data/trends/`. Grant the Cloud Run service account **Storage Object Viewer** on that bucket. Cloud Run reads the preset files for Taxi and Retail from the bucket and also uses it to assemble the Collisions ZIP. For local development, the app reads `demo_data/trends/` when `DEMO_BUCKET` is unset.

The upload flow imports CSVs into a DuckDB snapshot. In Cloud Run, the private workspace bucket stores that snapshot, glossary, and embeddings. Firestore in Native mode stores completed conversation turns. Grant the runtime service account **Storage Object User** on the workspace bucket and access to Vertex AI and Firestore. Cloud Run uses the service account's Application Default Credentials. The workspace bucket has soft delete disabled for the app's permanent deletion behavior.

```sh
gcloud run services update mr-query-git \
  --project "$PROJECT_ID" --region "$REGION" \
  --service-account "$RUN_SERVICE_ACCOUNT" \
  --update-env-vars "GOOGLE_CLOUD_PROJECT=$PROJECT_ID,WORKSPACE_BUCKET=$WORKSPACE_BUCKET,DEMO_BUCKET=$DEMO_BUCKET" \
  --cpu 1 --memory 1Gi --concurrency 4 --timeout 300 \
  --min-instances 0 --max-instances 3
```

The deployed app allows public access for the grader. The browser stores the most recent workspace's resume key. When you reopen that workspace, the app loads up to 30 completed turns and uses up to five of them as context for a new question.

## Data sources

- [NYC TLC trip data and zone lookup](https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page) and [Yellow Taxi dictionary](https://www.nyc.gov/assets/tlc/downloads/pdf/data_dictionary_trip_records_yellow.pdf). January–December 2025, **27,207** trips sampled with a fixed rule across the 12 months, the full zone lookup, and a small rollup of all **48,722,388** in-month pickup records in the published files.
- [Daqing Chen, Online Retail II, UCI Machine Learning Repository](https://doi.org/10.24432/C5CG6D), CC BY 4.0. December 2010–November 2011, **18,464** lines sampled by invoice ID to keep each invoice's lines together.
- [NYC Open Data Motor Vehicle Collisions – Crashes](https://data.cityofnewyork.us/d/h9gi-nx95), via a [pinned archive](https://huggingface.co/datasets/langutang/nyc-vehicle-crashes/tree/9ad21965be48b71f7ce734d8d1cde596a6c026d7). January–December 2023, **12,095** sampled crashes and **21,400** populated vehicle slots from those records.
