# Text-to-SQL Builder

Upload up to three CSVs and optional documentation. Review the draft glossary, approve table relationships, then ask questions. The assistant retrieves relevant glossary entries, runs read-only SQL, and shows the answer with the query, result rows, and recorded steps.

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

When switching examples, use **Workspace options → Start new and delete saved session**, then select the next dataset. The delete action removes the uploaded workspace and its conversation.

1. **Taxi join and monthly totals.** Select **NYC Yellow Taxi (2025)**, approve the relationship from `trips.PULocationID` to `zones.LocationID`, and select **Create assistant**. Ask “Which five Queens pickup zones had the most trips in the 2025 sample?” Expect JFK Airport **1,152**, LaGuardia Airport **673**, East Elmhurst **88**, Long Island City/Hunters Point **52**, and Astoria **49**. Then ask “Show recorded taxi trip totals by month in 2025. Which month had the most trips?” Expect 12 months from `taxi_monthly`, with **May** highest at **4,591,821**. For a data limitation, ask whether cash riders tip less than card riders. The assistant should explain that cash tips are missing.
2. **Retail and resume.** Select **UCI Online Retail II (Dec 2010–Nov 2011)**, retain the supplied cancellation definition, and create the assistant. Ask “How many distinct non-canceled invoices are in the sample for November 2011?” Expect **123**. Close the browser, reopen the same profile at the same address, and select **Resume last session**. Ask “What about France only?” Expect **2**, with the November date and cancellation rule still applied. For a trend, ask for the same sample count by month. Expect 12 months, from **60** in December 2010 to **123** in November 2011.
3. **Live upload and collision counts by month.** Under **NYC Motor Vehicle Collisions (2023)**, select **Download example files (ZIP)** and extract it. Drag `crashes.csv` and `vehicles.csv` into the drop zone and name the workspace **NYC Motor Vehicle Collisions (2023)**. Leave documentation blank. Select **Review uploaded data** to watch the upload and see the inferred glossary. Paste the contents of `glossary.txt` into **Additional definitions**, then approve the relationship from `crashes.collision_id` to `vehicles.collision_id`. If it was not suggested, select **Add a relationship** and choose those two columns. Select **Create assistant** and ask “For each month in 2023, count sampled crashes with at least two recorded vehicle slots. Return one row per month.” Expect 12 months, including **581** in January, **757** in May, and **619** in December. The query should count slots per collision before counting qualifying crashes.

## Class concepts

- **Text-to-SQL:** `QueryAgent.answer` in [agents.py](agents.py) plans a DuckDB query from the question, schema, approved relationships, and retrieved notes. [database.py](database.py) validates and executes the query.
- **Semantic RAG:** `CreationAgent.approve` embeds approved notes, and `QueryAgent.retrieve` ranks them by cosine similarity in [agents.py](agents.py). Workspace vectors are saved with the glossary.
- **Guardrails:** [database.py](database.py) restricts SQL to a single query over workspace tables, requires a confirmed relationship between queried tables, disables external access on the read-only connection, and caps query time and output.
- **Structured output:** Pydantic schemas in [models.py](models.py) define the Gemini outputs for workspace drafts, query plans, and result summaries.
- **Memory across sessions:** [storage.py](storage.py) saves completed turns. [agents.py](agents.py) passes recent questions, answers, and SQL to the query planner for follow-ups.

## Cloud Run deployment

Build from this directory after preparing the three demos. The [Dockerfile](Dockerfile) serves the UI and agents from one Cloud Run service. Add the deployed service URL here after deployment.

Set up a private Cloud Storage bucket and a Firestore database in Native mode. Use a dedicated workspace bucket with soft delete disabled, no object versioning, and no retention policy for the app's permanent deletion behavior. Keep the Firestore collection out of any backup policy if deleted conversations must be unrecoverable from backups. Grant the Cloud Run service account access to the bucket and the necessary Vertex AI and Firestore permissions. Cloud Run supplies Application Default Credentials to the app.

Cloud Storage keeps the uploaded table data in a DuckDB snapshot along with the glossary and embeddings. Cloud Run executes read-only DuckDB queries using a temporary copy, calls Gemini, and serves the UI. Firestore keeps completed conversation turns. For larger raw datasets, a future option is to ingest files directly into Cloud Storage and use [BigQuery](https://docs.cloud.google.com/bigquery/docs/loading-data-cloud-storage-parquet) for SQL execution.

```sh
gcloud run deploy text2sql-builder --source . \
  --project "$PROJECT_ID" --region "$REGION" \
  --service-account "$RUN_SERVICE_ACCOUNT" \
  --set-env-vars "GOOGLE_CLOUD_PROJECT=$PROJECT_ID,WORKSPACE_BUCKET=$WORKSPACE_BUCKET" \
  --memory 1Gi --concurrency 4 --timeout 300
```

For the grader link, grant invocation access to the grader or deploy an intentionally public revision with `--allow-unauthenticated`. The project currently uses the most recent browser workspace rather than user accounts. Cloud Storage holds the DuckDB snapshot and glossary. Firestore holds saved conversation turns. The browser stores the resume key and receives the last 30 completed turns on reopen, of which up to five are sent back as context for a new question.

## Data sources

- [NYC TLC trip data and zone lookup](https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page) and [Yellow Taxi dictionary](https://www.nyc.gov/assets/tlc/downloads/pdf/data_dictionary_trip_records_yellow.pdf). January–December 2025, **27,207** trips sampled with a fixed rule across the 12 months, the full zone lookup, and a small rollup of all **48,722,388** in-month pickup records in the published files.
- [Daqing Chen, Online Retail II, UCI Machine Learning Repository](https://doi.org/10.24432/C5CG6D), CC BY 4.0. December 2010–November 2011, **18,464** lines sampled by invoice ID to keep each invoice's lines together.
- [NYC Open Data Motor Vehicle Collisions – Crashes](https://data.cityofnewyork.us/d/h9gi-nx95), via a [pinned archive](https://huggingface.co/datasets/langutang/nyc-vehicle-crashes/tree/9ad21965be48b71f7ce734d8d1cde596a6c026d7). January–December 2023, **12,095** sampled crashes and **21,400** populated vehicle slots from those records.
