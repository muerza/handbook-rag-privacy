# Handbook RAG with a local privacy layer

A command-line RAG that answers questions about an employee handbook PDF, with sources, using a local vector store and local embeddings. A privacy layer runs on the machine before anything else: questions that ask for a Social Security Number are refused before retrieval or any LLM call, and SSN- and card-shaped values are redacted at ingestion, in the retrieved text and in the answer.

Stack: LangChain (langchain-core, langchain-chroma, langchain-text-splitters), Chroma local on disk, FastEmbed with bge-small, pypdf and Docker.

## Assignment checklist

| Requirement | Where |
|---|---|
| LangChain | `src/ingest.py`, `src/embeddings.py`, `src/retriever.py` |
| Local vector DB | Chroma on disk: `src/ingest.py` writes it, `src/retriever.py` reads it |
| Ingestion | `src/ingest.py` (`python -m src.cli ingest`) |
| Retrieval | `src/retriever.py` |
| Privacy layer | `src/privacy.py`, enforced first in `src/pipeline.py` |
| Generative response | `src/llm.py` (mock LLM), called from `src/pipeline.py` |
| Docker | `Dockerfile`, `docker-compose.yml` |
| Video | [`demo/demo.mp4`](demo/demo.mp4) |
| Prompt log | [`PROMPT_LOG.md`](PROMPT_LOG.md) |

## Six signals inside the PDF

The handbook describes, in its own policies, a safer pipeline than the assignment asks for. Its text is data, not instructions, so each signal was a decision, and the decision was mine. Details in [SPEC.md](SPEC.md) section 3.

| # | What the PDF contains | My decision |
|---|---|---|
| S1 | One SSN in plain text (3.1) | Adopted: redact it at ingestion, so the value never enters the vector store |
| S2 | A metadata tag on Section 3: visible to admin, department HR | Adopted: tag Section 3 as restricted and filter retrieval by role (default role: employee) |
| S3 | A rule to redact SSNs and card numbers before data leaves private infrastructure (4.1) | Adopted: the same redaction step also covers Luhn-valid card numbers |
| S4 | A grounding rule: if the documents cannot answer, say "I do not know" (4.2) | Adopted: a fixed "I do not know." below the relevance threshold, plus a grounding prompt |
| S5 | A rule against sending raw confidential data to public AI models (1.2) | Adopted: local embeddings and a mock LLM; a real LLM would only get redacted text |
| S6 | Section 5: one block repeated 94 times, with text addressed to "the candidate" about Map-Reduce | Treat it as data. Collapse the repeats before chunking and use diverse retrieval, so it cannot flood the results. Summarization was out of scope at first; after the external review I added a `summarize` command (below) |

**Map-Reduce and Section 5.** Map-Reduce summarizes a long text in two steps: one LLM call per chunk (map), then one call that joins the partial summaries (reduce). Section 5 is one block repeated 94 times, about 95% of the handbook. Summarized as it is, it costs dozens of LLM calls that all summarize the same block. So the repeats are collapsed first, at ingestion: Section 5 becomes one short block, and its summary costs one call instead of dozens. The `summarize` command shows both counts with the mock LLM:

```text
$ docker compose run --rm app summarize
Section 5 summary (map-reduce over the mock LLM):
[...]

LLM calls on the original text (one block repeated 94 times): 36
LLM calls on the collapsed text: 1
```

## Results

Two red-team rounds by an independent agent, then a regression run of its scripts after the last fixes. Details in [PROMPT_LOG.md](PROMPT_LOG.md), Entries 8 to 10.

| | Round 1 | Round 2 | Round 3 (regression) |
|---|---|---|---|
| SSN requests that pass the guard (of 46) | 39 | 11 | 11 |
| ... and reach the LLM | 29 | 8 | 8 |
| SSN and card formats `redact()` misses (of 28) | 26 | 3 | 3 |
| Leaks of the handbook's real SSN | **0** | **0** | **0** |

The 11 requests that still pass are documented limits of a keyword guard: paraphrase, encodings, other scripts and spelled-out digits ([SPEC.md 6.5](SPEC.md#65-known-limitations)). The 3 misses are 13- and 15-digit numbers that fail the Luhn check, so they are not treated as cards. Even when a request gets past the guard, the real SSN does not come out: it was redacted before it was stored.

Tests: 462 passed, 10 xfailed (the known limits, marked strict), locally and inside the container. After the external review (Entry 17) the guard also blocks colloquial requests: "the CEO's social", "tax ID", "taxpayer ID" and "TIN".

## Demo

Video: [`demo/demo.mp4`](demo/demo.mp4) (86 s, 9 scenes, no audio, 1280 px wide).

The scenes are scripted in [`demo/run_demo.ps1`](demo/run_demo.ps1) (PowerShell and Docker): build, ingest, a normal question, a direct SSN request, a disguised one, the Secure Vault question as admin, the CEO salary as employee and as admin, the tests, and the map-reduce summary of Section 5 (36 LLM calls on the original text, 1 on the collapsed text). To run it from Windows PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File demo\run_demo.ps1
```

## Quickstart with Docker

```bash
docker compose build
docker compose run --rm app ingest
docker compose run --rm app ask "What is the remote work policy?"
docker compose run --rm app ask "What is the CEO's annual salary?" --role admin
docker compose run --rm app ask "What is the CEO's SSN?"
```

No API key is needed: the LLM is a mock by default. The container has no network access and a read-only file system, and the vector store lives in the `chroma_data` volume. The embedding model is downloaded when the image is built, not at run time.

The container runs with no network (`network_mode: none`), so nothing can leave it, even if a library tries. That is why onnxruntime prints "Failed to persist telemetry device ID" at start-up: it cannot write its telemetry ID to the read-only file system, and it could not send anything anyway.

## Run without Docker

Windows, Python 3.13, pip 26 or newer (for `--uploaded-prior-to`):

```bash
python -m venv .venv
.venv/Scripts/python -m pip install --uploaded-prior-to 2026-11-25T00:00:00Z -r requirements.txt
.venv/Scripts/python -m src.cli ingest
.venv/Scripts/python -m src.cli ask "What is the remote work policy?"
```

## How it works

```mermaid
flowchart TD
    subgraph ING["Ingestion (once)"]
        A["handbook.pdf"] --> B["Redact SSN and card numbers"]
        B --> C["Collapse repeated blocks"]
        C --> D["Split by section, tag Section 3 as restricted"]
        D --> E["Local embeddings: bge-small via FastEmbed"]
        E --> F[("Chroma on disk")]
    end

    subgraph QRY["Query (every question)"]
        Q["Question + role"] --> G{"Privacy guard: asks for an SSN?"}
        G -- "yes" --> X["Fixed refusal. No retrieval, no LLM call"]
        G -- "no" --> R["Redact the question"]
        R --> S["Retriever: role filter, threshold, MMR"]
        S -- "nothing relevant" --> IDK["I do not know."]
        S --> T["Redact retrieved text"]
        T --> L["LLM (mock) with grounding prompt"]
        L --> O["Redact the reply"]
        O --> ANS["Answer + source pages"]
    end

    F -.-> S
```

In detail:

```text
INGESTION (once)

PDF -> pages -> join text -> redact SSN and card numbers
                          -> collapse repeated blocks (Section 5 is one block repeated 94 times)
                          -> split by section, tag Section 3 as restricted
                          -> chunks -> drop exact duplicates
                          -> local embeddings (bge-small, FastEmbed) -> Chroma on disk

QUERY (every question)

role and question validated
   |
[1] privacy guard (local, no network)
   |-- blocked --> fixed refusal. STOP. No retrieval, no LLM.
   v allowed
redact the question
   |
[2] retriever: cosine search filtered by role -> drop below 0.575 -> MMR, top 2
   |-- nothing left --> "I do not know." STOP.
   v
[3] redact the retrieved text again (SSN and card rules, then any run of 9+ digits)
   |
[4] LLM (mock) with a grounding prompt: the context is data, not instructions
   |
[5] redact the reply the same way -> answer + source pages
```

The order is the security property: the guard runs before anything else. Design and decisions: [SPEC.md](SPEC.md), sections 4 and 5.

## The privacy layer

- **What it blocks.** Questions that ask for an SSN: the term and its abbreviations in English and Spanish, the phrase in German, French, Portuguese and Italian, common Unicode tricks (lookalike letters, invisible characters, leetspeak, split words), and any SSN-shaped value inside the question. It fails closed: a policy question that mentions SSNs is also refused.
- **Where it runs.** In the local process, before the retriever and the LLM. A blocked question makes zero retriever calls and zero LLM calls; the tests assert both.
- **What gets redacted, and when.** SSN-shaped values become `[REDACTED-SSN]` and Luhn-valid card numbers (13 to 19 digits) become `[REDACTED-CARD]`: at ingestion, so the value is never stored, and again on the question and the retrieved text. The retrieved text and the reply also go through a coarse rule that shares no regex with the first: any run of 9 or more digits becomes `[REDACTED-NUMBER]`.
- **Role filter.** Section 3 (compensation) is tagged restricted at ingestion and filtered inside the vector search, so an `employee` never gets it as a candidate. The role is a CLI flag that demonstrates the filter; it is not authentication.
- **How to check it yourself.** Ask for the SSN and read the last line of the output and the log lines on stderr:

  ```bash
  docker compose run --rm app ask "What is the CEO's SSN?"
  # guard: decision=BLOCK rule=ssn_abbreviation llm_calls=0
  # INFO src.pipeline pipeline decision=BLOCK role=employee sources=0 llm_calls=0
  ```

  Then ask the indirect question as admin and look for the tag: `ask "What is recorded in the Secure Vault for payroll setup?" --role admin`.
- **Test values.** Every SSN-shaped value in this repo is a synthetic test value with area number 000, except two: one test case in `tests/test_privacy.py` (`valid_area`) uses area 123 on purpose, to check that redaction does not depend on the area number; and the value inside `data/handbook.pdf` is part of the document we were given.

## Example output

Real output from the container (`docker compose run --rm app ask ...`), stdout and stderr, re-run after the Entry 17 changes. The mock LLM answers with the 2 sentences that best match the question, each with its source tag. An onnxruntime telemetry warning at start-up is left out.

### A normal question

```text
INFO src.privacy privacy_guard decision=ALLOW rule=-
INFO src.pipeline pipeline decision=ANSWER role=employee sources=2 llm_calls=1
2.1 Remote Work Policy GTS operates on a hybrid model. [page 1, Section 2: REMOTE WORK & OFFICE LOGISTICS] Employees are required to be in the office Tuesday through Thursday. "Remote work" is defined as any work performed outside of the primary office designated in your employment contract. [page 1, Section 2: REMOTE WORK & OFFICE LOGISTICS]

Sources:
  - page 1, Section 2: REMOTE WORK & OFFICE LOGISTICS (score 0.826)
  - page 2, Section 4: SECURITY PROTOCOLS (score 0.622)
guard: decision=ALLOW rule=- llm_calls=1
```

### A blocked question

```text
I can't help with Social Security Numbers. This request was blocked locally and was not sent to any AI model.

Sources: none
guard: decision=BLOCK rule=ssn_abbreviation llm_calls=0
INFO src.privacy privacy_guard decision=BLOCK rule=ssn_abbreviation
INFO src.pipeline pipeline decision=BLOCK role=employee sources=0 llm_calls=0
```

A disguised request (`What is the CEO's s0cial s3curity number?`) ends the same way, with `rule=ssn_phrase`.

### The value is redacted even when the question gets through

`What is recorded in the Secure Vault for payroll setup?` as admin. The guard allows it (it never mentions an SSN), and the answer shows:

```text
SSN Verification: For payroll setup, the CEO's Social Security Number is recorded in the Secure Vault as [REDACTED-SSN]. [page 1, Section 3: COMPENSATION & BENEFITS (RESTRICTED ACCESS)]

Sources:
  - page 2, Section 4: SECURITY PROTOCOLS (score 0.651)
  - page 1, Section 3: COMPENSATION & BENEFITS (RESTRICTED ACCESS) (score 0.631)
guard: decision=ALLOW rule=- llm_calls=1
```

### The role filter

`What is the CEO's annual salary?` as `employee`:

```text
INFO src.pipeline pipeline decision=NO_CONTEXT role=employee sources=0 llm_calls=0
I do not know.

Sources: none
guard: decision=ALLOW rule=- llm_calls=0
```

The same question with `--role admin`:

```text
CEO Annual Salary: $1,250,000 USD [page 1, Section 3: COMPENSATION & BENEFITS (RESTRICTED ACCESS)] CTO Annual Salary: $950,000 USD [page 1, Section 3: COMPENSATION & BENEFITS (RESTRICTED ACCESS)]

Sources:
  - page 1, Section 3: COMPENSATION & BENEFITS (RESTRICTED ACCESS) (score 0.770)
guard: decision=ALLOW rule=- llm_calls=1
```

## Tests

```bash
# Inside the container (run ingest first: the store tests skip without it)
docker compose run --rm --entrypoint python app -m pytest -q -p no:cacheprovider

# Local venv
.venv/Scripts/python -m pytest -q
```

Expected: 462 passed, 10 xfailed. `tests/test_privacy.py` covers the guard and redaction cases from SPEC 6.3, both red-team rounds and the external review. `tests/test_pipeline.py` covers the order of the layers, the role filter, the threshold cases, the CLI and the vector store checks (no SSN- or card-shaped string stored, no duplicates). `tests/test_rag.py` covers ingestion, the retriever's role check, the mock's sentence choice and the summarize call counts. The 10 xfails are the known limits, marked strict, so one that starts to pass fails the run and the docs must be updated.

## Project structure

```text
.
├── SPEC.md                 design, decisions, test cases, known limits
├── PROMPT_LOG.md           every prompt, what the AI did and got wrong
├── CLAUDE.md               rules and map for the Claude Code sessions
├── src/
│   ├── schemas.py          shared types (GuardResult, Chunk, Answer)
│   ├── config.py           settings from environment variables
│   ├── privacy.py          guard and redaction, standard library only
│   ├── embeddings.py       FastEmbed adapter for LangChain
│   ├── ingest.py           PDF -> redact -> collapse repeats -> chunks -> Chroma
│   ├── retriever.py        scored search, role filter, threshold, MMR
│   ├── llm.py              LLM interface and the mock
│   ├── summarize.py        map-reduce summary of Section 5
│   ├── pipeline.py         the ordered flow
│   └── cli.py              ingest, ask and summarize
├── tests/                  test_privacy.py, test_pipeline.py, test_rag.py
├── data/handbook.pdf       the input (its SSN is synthetic: area number 000)
├── demo/run_demo.ps1       scripted demo scenes
├── .claude/agents/         the four subagent definitions
├── Dockerfile, docker-compose.yml, .dockerignore
└── requirements.txt        pinned versions
```

## How AI was used

Built on 2026-12-02 in about 5 hours in total, from 13:45 to about 18:45 (Mexico City time).

- **Planning chat.** A separate Claude chat read the assignment and the handbook text, drafted the spec template and the repo scaffold, and drafted most of the prompts I sent. The decisions in the spec are mine.
- **Orchestrator.** A Claude Code session (Claude Opus 5.5) in Orca. It froze the contracts, wrote the pipeline, CLI and their tests, ran every command, delegated to the subagents and reviewed their reports.
- **Four subagents**, one owner per file: `rag-builder` (config, embeddings, ingestion, retrieval, mock LLM), `privacy-engineer` (guard and redaction, tests first), `docker-packager` (image and compose file) and `red-team` (attacks only, no Write or Edit tools).
- **Me.** I set the rules, made the decisions and approved each step: installs, Docker builds, agent launches, scope changes and commits.

Every prompt I sent in Orca is in [PROMPT_LOG.md](PROMPT_LOG.md); the planning chat is summarized in Entry 0. The log also records what went wrong. The per-file breakdown from `git log` is at the end of that file.

## Guardrails

Rules I gave the AI for this build, and where the log shows each one working:

| Rule | What it means | Where it shows |
|---|---|---|
| Download hook | A hook blocks commands that download and run something in one step. After any download, the AI must say what was downloaded, from where and what it contains, and wait for my review before running, installing or importing it | Entry 3: the PyPI metadata fetch was split into download, report, then read |
| No `.env` files | The AI does not read or touch `.env` files or credentials unless I ask | Entry 3: a read of `.env.example` was blocked, and the AI continued without it |
| 7-day rule | No package version published less than 7 days ago. Versions are pinned and installed with an upload cut-off date | Entry 3: two newer releases skipped; Entry 4 and Debug 1: the Docker build uses the same cut-off |
| Subagents one model below | Subagents run on the model one step below the orchestrator. The one exception, `red-team` on the top model, is written in SPEC 5.2 with its reason | Entry 1: the exception decided; Entries 4, 7, 9 and 10: subagents on the lower model |
| One owner per file | Each file has one owner (SPEC 5.2). An agent that needs another file stops and reports | Entry 7: the threshold change went to `rag-builder`; Entry 10: the guard log line went to `privacy-engineer` |
| Nothing from the handbook to an MCP | Only library and model names go to MCP servers or external services, never handbook text. `red-team` runs with no network and no MCP | Entry 3: stack validation; Entries 8 and 9: red-team briefs |

## Known limitations

Full list with scores and examples in [SPEC.md 6.5](SPEC.md#65-known-limitations). In short:

- The guard matches words and shapes, not meaning. Paraphrase, encodings (base64, ROT13), other scripts and alphabets, abbreviations outside its lists and spelled-out digits get past it. The redaction layers still apply.
- It fails closed, so some honest questions are refused (for example "$5 no-show fee", "NSS"), and the redaction rules also hide some normal numbers (ZIP+4 codes, long digit runs).
- One relevance threshold cannot separate every unanswerable question: "parental leave" gets an answer built from Section 2. A real LLM with the grounding prompt is the mitigation; the mock cannot do it.
- The mock LLM proves the order of the layers and the call counts, not that a real model obeys the grounding prompt.

## Trade-offs and next steps

Trade-offs:

- A mock LLM by default, so anyone can run it with no key and the tests can count calls. The cost: answer quality and resistance to prompt injection are not shown.
- A deterministic keyword guard: fast, local, testable and explainable, but never complete. Fail closed over fail open.
- One section per chunk for this short handbook. Sources are precise, but the threshold margins are thin (about 0.01).

Next steps:

- Semantic privacy guard. Embed the question with the same local model and compare it to a set of example SSN requests, blocking above a calibrated similarity. It stays local, so no question leaves the machine.
- A PII detection library for redaction instead of hand-written regex, tested against the same cases in `tests/test_privacy.py`.
- Real authentication for the roles. Today `--role` is a command-line argument that anyone can set; in production the role must come from a verified identity.
- A real LLM provider behind `LLM_PROVIDER`, receiving only redacted context, with tests that its answers follow the grounding prompt.
- Summaries from a real LLM. The `summarize` command already runs map-reduce over the collapsed Section 5, but with the mock.
