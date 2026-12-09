1. User story
    The target user is anyone who wants to perform EDA on a dataset. For example, an analyst can use this interface to upload their data and analyze it without having to write SQL. This is the general flow of using the application: Upload dataset, documentation, and any other information about the data. Once uploaded a workspace is generated where the user can ask questions to analyze the data. The more detailed the documentation is, the better the workspace performs.
2. Design
The project contains three main agents:
 - Creation Agent: This Agent reads in the uploaded data (csv, json, etc.). If any descriptions are missing, the model will draft them. Once all generation completes, it will ask the user if the descriptions loaded and generated are correct. 
    Workspace Persistence: The most recent session context is saved. If a previous session exists the user is given the choice to load it. The browser saves the workspace ID so the user can return to a previous session using the same profile and URL. Previous session context is maintained by saving the DUCKDB file, approved glossary, and conversation through after the last completed turn. Cloud Storage is used ot save the DUCKDB and approved glossary files. Firestore saves the conversation history.
 - Query Agent: This agent handles querying the data after the user asks a question. Semantic RAG and Text-to-SQL are the main frameworks of this agent. Semantic RAG is used to provide relevant context on the data before creating the SQL query. Using the information from Semantic RAG, the agent generates the necessary SQL, validates it, and runs it with read-only access. The UI shows the result, trace, SQL, and context used. When the agent isn't sure about the SQL logic for a given question, the agent must ask the user for specificity and confirmation.
 - Result & Writer Agent: Displays the results of the Query Agent in a human-readbale way. This analyzes the trace and displays the steps taken to get to the answer. This agent also displays which steps used which concepts from the class (Text-to-SQL, semantic RAG, query gaurdrails, etc.).
- Reloading Previous Conversation:
    Prompt the user on whether they want to preload the previous conversation if they had to restart their browswer and have the same profile. If they say no, delete the saved DuckDB file, glossary, and conversation, then clear the browser’s saved workspace ID.
3. Evaluation
    I would have a set of sample queries for a couple different input datasets that I will use to assess how well the workspace and SQL generation performs. These queries will be used to specifically see whether the data was ingested properly and the SQL resulted in using the right tables to get to the right answer.
    Test the restart browser functionality. Reopenn the app in the same profile, resume a previous conversation, and ask a follow-up that depends on the previous answer. This verifies that the restored conversation is usable.
4. Token cost
    Maybe around $3 for generating a workspace and asking around a 1000 questions.
5. Metrics
These are just some of the few metrics but I would track these:
    - Track setup completion, time to first answer, the share of sampled answers that are correct, slow-response latency, and cost per question.
    - For now, I will measure query success as recieving the right answer using the right tables.
6. Risks
    I think the hardest part is making a generalizable solution out the box regardless of what the input is. I feel like for an input that has only the data and vague documentation will cause the Query agent to struggle when trying to come up with the correct sql logic. Another risk is since there is so much information to process cost of workspace generation can blow up if I don't handle that part of the pipeline correctly.
    Specifically, generating the SQL can be very hard as the data becomes much more complex. As next steps I would look into improving that.