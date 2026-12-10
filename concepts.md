Concept menu
Pick at least three concepts to include in your design, from at least two groups.

Larger groups come with larger expectations. Here, that means one extra concept per team member (2 team members => 4 concepts, 3 team members => 5 concepts).

**Tools and Harnesses**
Structured output
Guardrails
Human-in-the-loop approval
RunContext / State
Hooks
Dynamic instructions
Deferred tool loading
**Reasoning**
Inspecting reasoning tokens
Dynamic reasoning effort
**Evaluation**
An offline eval suite (a gold or silver dataset with deterministic checks)
Model-as-a-judge w/ golden example and/or rubric
pass@1, pass@k, pass^k
Online evals
A write-up on your hill-climbing loop
**Observability**
Tracing w/ OpenTelemetry or another standard hooked into an observability tool like Langfuse
**RAG**
Semantic RAG
Reranking
Hybrid search
Filesystem RAG
**Text2SQL**
Text2SQL
Named entity matching
Permissions on your data access
Generating charts
**Multi-Agent**
Agent-as-tool-call
Handoff
Parallel fan-out
Generator/Critic pattern
Router pattern
Inbox + background agents
Deep research
**Memory and Context**
Memory across sessions
Context trimming or truncation
Context summarization
KV-Cache-aware context management
**Coding Agents**
Code execution
Running code in a sandbox
Including a third-party MCP Server
Using your own MCP Server
Code-mode tool calling
Dynamically loading skills
If you build on an earlier project, your concepts must be new to it, or re-imagine the way you were using them. If you're unsure if your plan is acceptable, open a private message in the Ed Discussion board.

README Instructions:
    Your README.md should:
    Describe the project and link to the deployed agent.
    List three tasks for the grader to try. For each, give the exact steps and what the grader should see.
    List each concept you used and the file where it lives.

## Mr.Query implementation checklist

Verified ten concepts across five groups. The [README](README.md#class-concepts) explains how each concept works and links to its implementation.

### Tools and Harnesses

- [x] Structured output
- [x] Guardrails
- [x] Human-in-the-loop approval
- [x] RunContext / State

### RAG

- [x] Semantic RAG

### Text2SQL

- [x] Text2SQL
- [x] Permissions on your data access

### Multi-Agent

- [x] Generator/Critic pattern

### Memory and Context

- [x] Memory across sessions
- [x] Context trimming or truncation
