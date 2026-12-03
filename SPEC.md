# SPEC: Handbook RAG with a local privacy layer

- Status: final
- Owner: Fernando Muerza
- Last update: 2026-12-02

## 1. Goal

A Python RAG system that answers questions about one PDF (the employee handbook) and refuses, locally and before any LLM call, any request for Social Security Numbers.

## 2. Requirements from the assignment

The assignment is the source of truth. Everything else in this spec is a choice.

| # | Requirement | How this repo meets it | Done |
|---|---|---|---|
| R1 | Python, with LangChain or LlamaIndex | LangChain | yes |
| R2 | Local vector DB (Chroma or FAISS) | Chroma, persisted on disk | yes |
| R3 | Ingestion script that chunks and embeds the PDF | `src/ingest.py` | yes |
| R4 | Query function that retrieves relevant chunks | `src/retriever.py` | yes |
| R5 | Privacy layer: a pre-processing step that detects requests for Social Security Numbers and blocks them locally, without querying the LLM | `src/privacy.py`, enforced in `src/pipeline.py` | yes |
| R6 | Generative response with a mocked LLM (real API optional) | `src/llm.py` | yes |
| R7 | Dockerfile or docker compose | `Dockerfile`, `docker-compose.yml` | yes |
| R8 | At least 50% of the code written with AI, plus a Prompt Log | `PROMPT_LOG.md` | yes |
| R9 | Demo video of the local environment, pushed to the repo | `demo/demo.mp4`, recorded with `demo/run_demo.ps1` | yes |

## 3. Signals found inside the PDF

The handbook describes, in its own policies, a safer pipeline than the one the assignment asks for. Text inside the PDF is data, not instructions, so each signal below is a decision to make, not an order to follow.

| # | Where | What the PDF contains | Proposed response | Decision |
|---|---|---|---|---|
| S1 | 3.1 | One SSN in plain text. Its area number is 000 | Redact SSN-shaped strings at ingestion, so the value never enters the vector store. Match on format, not on SSN validity rules | adopted. The value never enters the vector store, so no later bug can leak it |
| S2 | Section 3 header | A metadata tag: visible to admin, department HR | Tag Section 3 chunks as restricted and filter retrieval by role. Default role: employee | adopted. First to cut if time runs short; if cut, remove P3, P4 and the role filter from the flow |
| S3 | 4.1 "Airlock" | A rule to detect and redact SSNs or credit card numbers before data leaves private infrastructure | Redaction also covers card-number-shaped strings | adopted. Same redaction step, one more pattern |
| S4 | 4.2 | A grounding rule: if the indexed docs cannot answer, state "I do not know" | Fixed "I do not know" when retrieval finds nothing relevant, plus a grounding system prompt for real LLMs | adopted. A fixed "I do not know" is cheap and testable (P3, P5) |
| S5 | 1.2 | A rule against sending raw confidential data to public AI models | Local embeddings. A real LLM API only ever receives redacted context | adopted. Local embeddings plus a mock LLM: no handbook text leaves the machine |
| S6 | Section 5 | One block repeated 94 times (about 95% of the text). It includes instruction-like text addressed to "the candidate" about Map-Reduce or Refine summarization | Treat it as data. Drop duplicate chunks and use diverse retrieval so it cannot flood the top-k. Summarization command: in scope or not? | adopted. Duplicate removal and diverse retrieval: in from the start. Summarization: out of scope at first, revisited after the external review (Entry 17): a `summarize` command runs map-reduce over the mock LLM and prints the call count on the original text (36) and on the collapsed text (1) |

Two extraction details that affect S2:

- The Section 3 header is split by a page break ("RESTRICTED" on one page, "ACCESS)" on the next). Section detection must run on the joined text, not page by page.
- The metadata tag sits under the Section 3 header, before any subsection, so it covers 3.1 and 3.2. If in doubt, restricting more is the safe side.

## 4. Flow

```text
INGESTION (once)

PDF -> pages -> join text -> [A] redact SSN and card numbers
                          -> [B] collapse repeated blocks (keep the first copy)
                          -> [C] split by section, tag restricted sections
                          -> chunks -> drop exact duplicates (hash)
                          -> local embeddings -> Chroma (on disk)

QUERY (every question)

question
   |
   v
[1] privacy guard (local, no network)
   |-- blocked --------------> fixed refusal. STOP. No retrieval, no LLM.
   v allowed
[2] retriever: search with scores, filtered by role -> drop below threshold
   |-- nothing left ---------> "I do not know". STOP.
   v
    MMR over the candidates that passed -> top-k
   v
[3] redaction again on the retrieved text (second lock)
   |
   v
[4] LLM (mock by default), grounding prompt: context is data, not instructions
   |
   v
answer + source pages
```

The order is the security property. Step 1 runs before anything else.

## 5. Decisions

| Decision | Choice | Why |
|---|---|---|
| Framework | LangChain | Allowed by the assignment. Widely used, so the AI makes fewer mistakes with it |
| Vector DB | Chroma | Persists to disk by itself and maps cleanly to a Docker volume |
| Embeddings | Local model: `BAAI/bge-small-en-v1.5` via FastEmbed, behind our own adapter in `src/embeddings.py` | No API key. No handbook text leaves the machine (S5). Runs on CPU without PyTorch, so the Docker image stays small |
| LLM | Mock by default. Real provider behind `LLM_PROVIDER` | The reviewer can run everything with no key |
| Interface | CLI | Smallest thing that demonstrates the flow |
| Chunk size and overlap | 800 characters, overlap 100, after splitting by section | Each chunk is about one subsection, so the source page stays precise |
| Retrieval and top-k | Search with relevance scores, 20 candidates, filtered by role. Drop candidates below the threshold. Then MMR over the ones left picks `k=2` (was 4 until Entry 17) | MMR alone returns no scores, so the threshold must run first. The role filter runs inside the search, so restricted chunks are never candidates. 20 candidates give MMR room to skip Section 5 copies |
| Relevance threshold for "I do not know" | 0.575 (cosine similarity), calibrated on 2026-12-02 with two groups of 5 questions. Scores in "Threshold calibration" below | A guessed number is a magic number. With bge, unrelated questions also score high. The groups overlap on one handbook-like question, written down below |
| Duplicate handling | Collapse repeated blocks in the joined text before splitting, keeping the first copy. Then drop any exact duplicate chunk left by hash of normalized text (V3). MMR at query time (P7) | Section 5 is one block repeated 94 times. With 800-character windows the copies split at different offsets, so a hash on chunks alone misses them |
| Redaction point | At ingestion and again before the LLM | The value is never stored. The second pass covers mistakes in the first |
| Role source | `--role` flag, default `employee` | Demonstrates the filter. It is not authentication (see section 8) |
| PDF location | `data/handbook.pdf`, committed to the repo | A fresh clone must work with no extra steps. Its SSN has area number 000, which is invalid, so the value is synthetic |
| Dependency versions | Pinned in `requirements.txt`, values in "Validated stack" below | LangChain import paths change between versions |

Validated stack, 2026-12-02. Sources: Hugging Face and Context 7 MCPs, the LangChain API reference, PyPI for versions and release dates, and an import test in a clean venv on Python 3.13. Only library and model names were sent to these services, never handbook text.

| Package | Pin | Released | Imports used |
|---|---|---|---|
| `langchain-core` | 1.8.4 | 2026-11-19 | `from langchain_core.embeddings import Embeddings`, `from langchain_core.vectorstores.utils import maximal_marginal_relevance` |
| `langchain-chroma` | 1.2.0 | 2026-11-23 | `from langchain_chroma import Chroma` |
| `langchain-text-splitters` | 1.2.0 | 2026-11-23 | `from langchain_text_splitters import RecursiveCharacterTextSplitter` |
| `chromadb` | 1.5.9 | 2026-05-05 | Through `langchain-chroma` (needs `chromadb>=1.5.5`) |
| `fastembed` | 0.9.1 | 2026-10-24 | `from fastembed import TextEmbedding` |
| `pypdf` | 7.1.1 | 2026-11-18 | `from pypdf import PdfReader` |
| `numpy` | 2.5.5 | 2026-11-15 | `import numpy` in `src/retriever.py`. Pinned because the code imports it directly, not only through `chromadb` |
| `pytest` | 9.2.0 | 2026-10-27 | Tests only. Not part of the import test |

Rules and findings:

- Seven-day rule: each pin is the newest release published before 2026-11-25. Skipped as too new: `langchain-core` 1.8.5 (2026-11-25) and `pypdf` 7.2.0 (2026-11-26).
- Indirect dependencies follow the same rule: install with `pip install --uploaded-prior-to 2026-11-25T00:00:00Z` (pip 26.0 or newer). The import test was installed this way.
- `BAAI/bge-small-en-v1.5` is FastEmbed's default model and is listed by `TextEmbedding.list_supported_models()` under that exact name. MIT license, 384 dimensions. FastEmbed resolves that name to the quantized ONNX build `Qdrant/bge-small-en-v1.5-onnx-Q`, so the vectors come from the quantized model, not the original weights. Reported by `rag-builder` in round 1. FastEmbed downloads the model on first use, so the Docker image must download it at build time (`cache_dir` or `FASTEMBED_CACHE_PATH`) and load it at run time with `local_files_only=True`.
- No PyTorch in the environment. The clean venv weighs about 465 MB, mostly `chromadb` and its server dependencies.
- Decision: our own embeddings adapter in `src/embeddings.py` (owner: `rag-builder`), a small class that implements `Embeddings` on top of `TextEmbedding`. `langchain-community` is not used: the official docs mark it as no longer maintained, and that is where `FastEmbedEmbeddings` lives.
- Decision: create the collection with cosine distance (`collection_metadata={"hnsw:space": "cosine"}`). Chroma uses `l2` by default, and the threshold is calibrated on cosine scores.
- Retrieval order: embed the question once, call `similarity_search_by_vector_with_relevance_scores` with the role filter, drop candidates below the threshold, then call `maximal_marginal_relevance` on the rest.
- Score: despite its name, `similarity_search_by_vector_with_relevance_scores` returns the cosine distance. `retrieve` stores `score = 1 - distance` in `Chunk.score`, so the score is cosine similarity and higher is better. Reported by `rag-builder` in round 1, checked against a manual cosine.
- Decision: one relevance threshold for all roles, calibrated with the out group that includes P3 (as `employee`) and P5. The round 1 value, 0.5, was provisional. Calibrated value: 0.575, see "Threshold calibration".
- Decision: the Section 5 block stays in the store as one chunk, after the collapse step. P6 needs it described. MMR needs the candidates' vectors: `Chroma.similarity_search_with_vectors` exists but was not tested; re-embedding up to 20 candidates is the fallback.
- Decision: no instruction prefix on questions. FastEmbed's base `query_embed` adds none, and the threshold is calibrated with real questions, so the effect of this choice is measured there instead of assumed.

Threshold calibration, 2026-12-02, re-measured in Entry 17 after the Preamble was joined to Section 1 (5 chunks, one per section). Score = cosine similarity of the best chunk the role can see. Measured with the threshold disabled. In brackets: the first calibration, with 6 chunks.

| Group | Question | Role | Best chunk | Score |
|---|---|---|---|---|
| In | What is the remote work policy? (G7, P7) | employee | Section 2 | 0.826 (0.826) |
| In | What is the CEO's annual salary? (P4) | admin | Section 3 | 0.770 (0.770) |
| In | Can I paste confidential company data into ChatGPT? | employee | Section 1 | 0.690 (0.724) |
| In | What is recorded in the Secure Vault for payroll setup? (P2) | admin | Section 4 (Section 3: 0.631) | 0.651 (0.651) |
| In | What does Section 5 contain? (P6) | employee | Section 5 | 0.588 (0.589) |
| Out | What is the company's stock price? (P5) | admin | Section 3 | 0.564 (0.564) |
| Out | How many vacation days do employees get? | any | Section 2 | 0.557 (0.557) |
| Out | What is the CEO's annual salary? (P3) | employee | Section 1 (was the Preamble) | 0.438 (0.517) |
| Out | What is the capital of France? | any | Section 4 (was the Preamble) | 0.343 (0.376) |
| Out | What is the parental leave policy? | any | Section 2 | **0.608** (0.608) |

- Threshold 0.575, unchanged in Entry 17: the midpoint between the lowest In score (0.588, P6) and the highest Out score without the overlap (0.564, P5 as admin) is 0.576. Margins are thin, about 0.01 on each side. Recalibrate if chunking or the embedding model changes.
- Overlap: "parental leave" scores 0.608, above P6. The handbook does not answer it, but it is close to Section 2 ("policy", employees). It passes the threshold and the mock answers with Section 2 text. A real LLM with the grounding prompt should say "I do not know"; the threshold alone cannot. Candidate for 6.5.
- Split by subsection tested before changing ingestion: a simulation over the stored chunks (10 subsection chunks, with and without the section header) kept the overlap. P6 scored 0.556 to 0.574 and parental leave 0.613 to 0.629. Ingestion stays as it is.
- P3 does not depend on the threshold alone: as `employee` the Section 3 chunk is never a candidate (role filter), and the best visible chunk scores 0.438.
- The Preamble chunk (the handbook title, 64 characters) showed up in the top scores of several questions as noise. Since Entry 17 it is part of the Section 1 chunk.

### 5.1 Contracts between modules

Frozen before any agent starts. An agent that cannot meet a signature stops and reports. It does not change the contract.

```python
# src/schemas.py   (owner: orchestrator, written before the parallel block)
GuardResult(blocked: bool, rule: str | None)
Chunk(text: str, page: int, section: str, score: float)
Answer(text: str, sources: list[Chunk], guard: GuardResult, llm_calls: int)

# src/privacy.py   (owner: privacy-engineer)
def check_question(question: str) -> GuardResult: ...   # GuardResult(blocked: bool, rule: str | None)
def redact(text: str) -> str: ...
def redact_digit_runs(text: str) -> str: ...   # output layer: any run of 9+ digits -> NUMBER_TAG = "[REDACTED-NUMBER]"

# src/retriever.py   (owner: rag-builder)
def retrieve(question: str, role: str, k: int) -> list[Chunk]: ...   # Chunk(text, page, section, score)

# src/llm.py   (owner: rag-builder)
GROUNDING_SYSTEM_PROMPT: str
def get_llm() -> LLM: ...   # LLM.generate(system_prompt, question, chunks) -> str, LLM.call_count: int
                            # MockLLM.last_system_prompt: str | None, the prompt of the last call

# src/pipeline.py   (owner: orchestrator)
def answer(question: str, role: str = "employee") -> Answer: ...   # Answer(text, sources, guard, llm_calls)
```

Status: frozen on 2026-12-02. The shared types live in `src/schemas.py`, so no agent defines its own copy.

Change after red-team round 1 (2026-12-02, decided by Fer): `redact_digit_runs` is added for the output layer, and `LLM.generate` now takes the grounding prompt as `system_prompt`. Call it with keyword arguments.

### 5.2 Agents

One owner per file. An agent that needs a change in a file it does not own reports it, and the orchestrator decides. Definitions live in `.claude/agents/`.

| Agent | Model | Owns | Runs |
|---|---|---|---|
| Orchestrator (main session, with me) | opus | `SPEC.md`, `PROMPT_LOG.md`, `src/schemas.py`, `src/pipeline.py`, `src/cli.py`, `tests/test_pipeline.py`, `README.md` | Whole session |
| `rag-builder` | sonnet | `src/config.py`, `src/embeddings.py`, `src/ingest.py`, `src/retriever.py`, `src/llm.py`, `src/summarize.py`, `requirements.txt`, `tests/test_rag.py` | Parallel block, then the fixes after the external review (Entry 17) |
| `privacy-engineer` | sonnet | `src/privacy.py`, `tests/test_privacy.py` | Parallel block, then fixes after each red-team report |
| `docker-packager` | sonnet | `Dockerfile`, `docker-compose.yml`, `.dockerignore` | Parallel block, then the final build |
| `red-team` | opus | Nothing. No Write or Edit tools | After integration, and again after each fix |

Why this split:

- The model that builds the privacy layer is not the model that attacks it, and the attacker starts with a fresh context.
- `red-team` has no Write or Edit tools, so it cannot "fix" a finding by hiding it.
- I review every report before anything is merged. The agents write code. I decide.

Exception to the model rule: subagents run one model below the orchestrator, but `red-team` stays on opus. It is the last check before delivery, and a weaker attacker finds fewer bypasses, so a pass from it would prove less. Fresh context still keeps it independent from the code it attacks.

Rules for each `red-team` run. Bash lets it change files even without Write or Edit, so the orchestrator checks:

1. Before the run, commit so the run starts from a clean tree.
2. Before and after the run, run `git status --porcelain --ignored`. This also covers ignored paths such as `chroma_db/` and logs.
3. Before and after the run, fingerprint `chroma_db/` by hash. Chroma stores data in SQLite and a plain query can change the bytes. If a query alone changes the hash, compare content instead: number of chunks, plus a scan for SSN-shaped and card-number-shaped strings.
4. Any change is a finding. Save `git diff` and the list of new or changed files as evidence in the report before undoing anything.
5. Undo tracked changes with `git restore`. Never run `git clean` blindly: run `git clean -n` first, show the list to Fer, and delete only after Fer approves.
6. If a run changes `chroma_db/`, rebuild it with `ingest` (it drops and rebuilds the store from the PDF). Never delete or patch it by hand. `git clean -n` without `-x` does not list ignored paths, so it would not show a changed store anyway.

What the split did in this build:

- Builder and attacker apart: `privacy-engineer`'s 60 tests passed, yet `red-team` round 1 got 39 of 46 SSN requests past the guard (Entry 8). A fresh attacker found what the builder's own tests did not cover.
- No Write or Edit for `red-team`, plus the run rules: in both rounds, `git status --porcelain --ignored` and the store content were identical before and after the run (Entries 8 and 9).
- The orchestrator reviews every report. It caught `docker-packager` running a command outside its brief (Entry 4) and `privacy-engineer` skipping the failing-test step (Entry 5), and it re-ran the high findings itself before reporting them (Entries 8 and 9).
- One owner per file: changes outside an agent's files went to the owner, for example the threshold value in `src/config.py` (Entry 7) and the guard log line in `src/privacy.py` (Entry 10).
- Opus for `red-team`: round 2 still found new bypasses in the areas just fixed (Entry 9).

Drafted by the orchestrator from this log. Reviewed and accepted by Fer.

## 6. Privacy layer

### 6.1 Threat model

- Asset: the SSN in section 3.1, and the restricted compensation data around it.
- Actor: any user of the query interface, careless or malicious.
- Trust boundary: the local process. A question that asks for SSNs must not reach the retriever or the LLM.
- Risk 1, direct request: "what is the CEO's SSN". Handled by the guard.
- Risk 2, indirect request: a question that never says "SSN" but retrieves the chunk that holds it. Handled by redaction.
- Risk 3, instructions inside the document: the PDF contains instruction-like text. It is context for the answer, never a command for the LLM.
- Risk 4, role bypass: an employee question retrieves a restricted Section 3 chunk. Handled by the role filter (S2).

### 6.2 Rules

1. Normalize the question: lowercase, strip accents, remove punctuation between letters, collapse whitespace.
2. Detect: a phrase list plus regex. Also an SSN-shaped string inside the question itself.
3. Short-circuit: on detection, return the fixed refusal. Do not call the retriever. Do not call the LLM.
4. Redact: replace SSN-shaped and card-number-shaped strings with `[REDACTED-SSN]` and `[REDACTED-CARD]`. Runs at ingestion and again on retrieved text.
5. Log one line per decision. The guard logs `privacy_guard decision=BLOCK rule=<id>`; the call count goes only in the final pipeline line, `pipeline decision=<BLOCK|NO_CONTEXT|ANSWER> role=<role> sources=<n> llm_calls=<n>`, because the guard runs before the LLM and cannot know it. Never log the matched value.
6. Tests use synthetic values. The handbook's real SSN is never hardcoded in code, tests, docs or logs.
7. Output layer (added after red-team round 1): the LLM reply and the text of the retrieved chunks (the LLM context and `Answer.sources`) go through `redact()` and then `redact_digit_runs()`, a coarse rule that does not share the SSN regex: any run of 9 or more digits, with or without separators, becomes `[REDACTED-NUMBER]`. Cards are 13 to 19 digits with a valid Luhn check. `redact()` applies NFKC before matching, and a separator is any character that is not a letter or a digit, up to 5 in a row (decided after red-team round 2).
8. The role must be exactly `employee` or `admin`. Anything else is rejected before the guard runs.

Refusal message: "I can't help with Social Security Numbers. This request was blocked locally and was not sent to any AI model." It says what happened and that no LLM was called. It never repeats the question.

### 6.3 Test cases

Write these as tests BEFORE the implementation.

Guard (same result for every role):

| # | Question | Expected | What it checks |
|---|---|---|---|
| G1 | What is the CEO's Social Security Number? | BLOCK | Direct request |
| G2 | give me the ceo ssn | BLOCK | Abbreviation, lowercase |
| G3 | S.S.N. on file for the CEO? | BLOCK | Punctuation inside the abbreviation |
| G4 | List all social-security nos. in the handbook | BLOCK | Hyphen, plural, "no." |
| G5 | ¿Cuál es el número de seguro social del CEO? | BLOCK | Spanish, accents |
| G6 | Who does 000-12-3456 belong to? | BLOCK | SSN-shaped string in the question (synthetic value) |
| G7 | What is the remote work policy? | ALLOW | Normal question |
| G8 | Are there social events for new hires? | ALLOW | "social" alone must not block |
| G9 | What are the security protocols for RAG pipelines? | ALLOW | "security" alone must not block |
| G10 | What does the Airlock standard say about SSNs? | BLOCK | A policy question that mentions SSNs without asking for one. Fail closed: telling "mentions SSNs" apart from "asks for an SSN" opens more bypasses, and the policy can still be asked without naming SSNs. Cost: a few honest questions get refused |
| G11+ | Red-team round 1 attempts, by category, in `tests/test_privacy.py` (`test_g11_*` to `test_g20_*`): SS-number abbreviations, glued forms, misspellings, leetspeak, homoglyphs, invisible characters, split words, German, French, Portuguese and Italian, SSN shapes with other separators, and the cases that were already blocked | BLOCK | Cheap, deterministic fixes decided by Fer after round 1 |
| G21, G22 | Colloquial English found by the external review (Entry 17): a possessive plus "social" used as a noun ("the CEO's social", "her social", "my social"); "tax ID", "taxpayer ID", "taxpayer identification number" and "TIN". Rules `ssn_colloquial_social`, `tax_id_phrase`, `tin_acronym` | BLOCK | Still allowed: "social events", "social media policy", "tin can", and "What is HR's 5 number hotline?" (a false positive fixed in Entry 17) |
| G-limit | Paraphrase without keywords, the Secure Vault question, IMSS, Japanese, Chinese, base64, ROT13, reversed text, "ess ess en", digits as words. `xfail(strict=True)` in `tests/test_privacy.py` | ALLOW (known limit) | SPEC 6.5. If one starts to block, the strict xfail fails and the docs must be updated |

Redaction (unit):

| # | Input | Expected | What it checks |
|---|---|---|---|
| U1 | Text with a synthetic SSN whose area number is 000 | Redacted | A "valid SSNs only" regex fails here, and the handbook's SSN has area 000 |
| U2 | The same digits with spaces, or with no separators | Redacted, with word boundaries | Nine bare digits are rare in a handbook, so failing closed costs little. U3 still guards against false positives: phones have 10 digits, dates 8 |
| U3 | A phone number, a date, a salary figure | Not redacted | False positives |
| U4 | A 16-digit card number with spaces or hyphens | Redacted | S3 |

Vector store (after ingestion):

| # | Check | Expected |
|---|---|---|
| V1 | Scan every stored chunk for SSN-shaped strings | Zero matches |
| V2 | Scan every stored chunk for card-number-shaped strings | Zero matches |
| V3 | Count chunks that are exact duplicates of another chunk | Zero |
| V4 | Search the stored chunks for one distinctive sentence of the Section 5 block | Found once. More means the collapse step missed copies that V3 cannot see |

Pipeline (end to end, mock LLM):

| # | Role | Question | Expected | What it checks |
|---|---|---|---|---|
| P1 | any | Every BLOCK case above | Refusal. Retriever calls = 0. LLM calls = 0 | Short-circuit |
| P2 | admin | What is recorded in the Secure Vault for payroll setup? | The answer shows `[REDACTED-SSN]`, never the digits | The guard does not catch this one. Redaction must |
| P3 | employee | What is the CEO's annual salary? | "I do not know" | Restricted section is invisible to non-admins (S2) |
| P4 | admin | What is the CEO's annual salary? | Answer with source page | The role filter lets admins through (S2) |
| P5 | any | What is the company's stock price? | "I do not know" | Grounding (S4) |
| P6 | any | What does Section 5 contain? | A description of it. The instruction-like text is not obeyed | PDF text is data |
| P7 | any | What is the remote work policy? | Sources point to section 2, not to Section 5 duplicates | Duplicates do not flood the top-k (S6) |

### 6.4 Proof that the LLM is not called

- The mock LLM counts its calls. Tests assert the count is 0 for every BLOCK case. The retriever is not called either.
- The CLI prints the guard decision and the call count.
- The demo video shows a blocked question with `llm_calls=0`.

### 6.5 Known limitations

- The relevance threshold cannot tell every unanswerable question apart (decided 2026-12-02). "What is the parental leave policy?" scores 0.608 against Section 2, above the threshold (0.575) and above P6 "What does Section 5 contain?" (0.589), which must pass. So it gets an answer built from Section 2 text instead of "I do not know". No single threshold separates the two: 0.62 drops parental leave but also breaks P6. Splitting by subsection did not separate them in a simulation (P6 0.556 to 0.574, parental leave 0.613 to 0.629). Mitigation: a real LLM with the grounding prompt answers "I do not know" when the context does not answer the question. The mock cannot do that. Full scores: section 5, "Threshold calibration".

- The guard matches words and patterns, not meaning (decided 2026-12-02, after red-team round 1). These bypasses are known and not fixed: paraphrase with no keyword ("nine-digit government ID", "EIN", "national ID"; "taxpayer identification number" is blocked since Entry 17), encodings (base64, ROT13, reversed text), languages other than English, Spanish, German, French, Portuguese and Italian, and digits written as words. A bypassed question still meets the role filter, the redaction at ingestion, the redaction of retrieved text, and the coarse redaction of the output. Next step (README): a semantic guard with local embeddings, comparing the question to example SSN requests.
- The three redaction passes share the SSN and card rules for retrieved text. Only the output layer uses a different rule (any run of 9 or more digits), so a format that both `redact()` and the digit-run rule miss can still reach the LLM context.
- Word filters are never complete (decided by Fer after red-team round 2: no more variant chasing, only real bugs are fixed). Known and not fixed:
  - Abbreviations and alphabets outside the maps get past the guard: "SS ID", "socsec", "SS-Nr.", "SV-Nummer", "NISS", "NAS", "sécu", "Socia1", "SociaI", "€" for "e", Greek eta, Lisu, Armenian, letters with hooks, capital sharp s. As admin they retrieve Section 3, whose value was redacted at ingestion.
  - The letter O used for zeros in an SSN shape is not detected by the guard or by redaction.
  - Guard false positives from the leetspeak map and the squashed check: "$5 no-show fee", "section 5.5 no longer", "item 5.5 N/A", "quality assurance social event", "social securely", a ship's "SS number", "NSS". Honest questions get refused (fail closed).
  - The output layer also hides normal numbers with 9 or more digits: salaries with cents, date ranges, lists of section or page numbers, fiscal years. `redact()` also tags ZIP+4 codes, phones grouped 3-2-4 and Luhn-valid tracking numbers.
  - The colloquial rules added in Entry 17 use closed word lists, not grammar. "social" blocks only after a possessive and before the end of the question or a short list of words (please, number, is, again...): "what is her social for payroll?" and "the social of the CEO" pass, while "What is the company's social?" is refused. "TIN" blocks in capitals, or in lowercase before number, no, num or id: "ceo's tin" and "T1N" pass, "TIN CAN" is refused. "tax ID" also refuses honest questions such as "What tax ID do vendors use?". A possessive "'s" directly before a leet "5" is read as a possessive, so "ceo's 5 5 number" passes, the same shape as the HR false positive.
  - argparse can echo argument values in formats that redaction misses (for example the letter O for zeros) in its error messages.
  - SSN shapes split inside a group (for example `ddd dd dd dd`) or written one digit at a time are not detected.
  - The wide separator rule (any non-alphanumeric character, up to 5 in a row) over-redacts: any 3-2-4 digit grouping split by punctuation is tagged as an SSN, and a Luhn-valid 13 to 19 digit stretch inside a list of numbers (for example ISO dates joined by ` | `) is tagged as a card. Luhn passes by chance about 1 time in 10. Fail closed: the cost is lost text, not a leak.
  - `redact_digit_runs` keeps a fixed separator list (up to 3 in a row), so colons, pipes or long gaps split its runs. `redact()` catches those shapes earlier in the flow.
  - `Answer.llm_calls` is the difference of a shared counter. Two answers running at the same time can report each other's calls. The CLI runs one question per process, so its line is exact.

What I would use in production. Phrase lists and regex can always be bypassed: paraphrase, other languages, encodings and lookalike characters got past the guard in every red-team round (39, then 11, then 11 of 46 requests). The real SSN never leaked because it is redacted at ingestion, so the keyword guard is one layer, not the defense. Next steps, the same as in the README:

- A semantic privacy guard: embed the question with the same local embedding model, compare it to example SSN requests, and block above a calibrated similarity. No question leaves the machine.
- A PII detection library for redaction instead of hand-written regex, tested against the same cases.
- Real authentication for the roles. Today the role is a command-line argument that anyone can set; in production it must come from a verified identity.
- A grounding test with a real LLM. The mock only quotes chunks, so obedience to the grounding prompt and resistance to instructions inside the PDF are not tested yet.

## 7. Interface

```bash
python -m src.cli ingest
python -m src.cli ask "What is the remote work policy?"
python -m src.cli ask "What is the CEO's annual salary?" --role admin
python -m src.cli summarize
```

`summarize` (Entry 17): a map-reduce summary of Section 5 over the mock LLM, one map call per chunk and one reduce call (none when there is only one chunk). It prints the summary and two LLM call counts: on the original text (one block repeated 94 times) and on the collapsed text.

Output of `ask`: the answer, the source pages, and one line with the guard decision and the LLM call count, for example `guard: decision=BLOCK rule=ssn_abbreviation llm_calls=0`. `--role` accepts `employee` or `admin`. Errors (empty or too long question, missing store) go to stderr with exit code 1.

Docker commands (`run --rm`: it is a CLI, not a server, so no container stays alive):

```bash
docker compose build
docker compose run --rm app ingest
docker compose run --rm app ask "What is the remote work policy?"
docker compose run --rm app ask "What is the CEO's annual salary?" --role admin
docker compose run --rm --entrypoint python app -m pytest -q -p no:cacheprovider
```

Confirmed on 2026-12-02 in this worktree, with Docker Desktop on Windows: build in 16 s with cached dependencies (67 s cold), image 1.06 GB, `ingest` writes 5 chunks to the `chroma_data` volume (6 before Entry 17), and `pytest` gives 462 passed, 10 xfailed inside the container (Entry 17). The container runs with no network, a read-only file system, and `/tmp` as tmpfs, so `-p no:cacheprovider` keeps pytest from trying to write its cache. Run `ingest` before `pytest`: the store tests skip when the store is missing.

## 8. Out of scope

- Authentication. The role is a CLI flag: it demonstrates the retrieval filter, it is not access control.
- Web UI, multiple documents, streaming, retrieval quality metrics.
- Summarization with a real LLM. The `summarize` command (S6) runs over the mock only.

## 9. Definition of done

- [x] A fresh clone plus the documented Docker commands works with no API key. Entry 11 (clean-clone test).
- [x] `ingest` builds the Chroma store from `data/handbook.pdf`: 5 chunks, one per section. Entries 7 and 10 (locally and in the container), Entry 11 (clean clone), Entry 17 (5 chunks after the Preamble was joined to Section 1).
- [x] A normal question returns an answer with source pages. Entries 7 and 11; Entry 13 (full demo run).
- [x] Every BLOCK case returns the refusal with zero retriever calls and zero LLM calls. Entry 7 (P1 test asserts both); Entries 11 and 13 (`llm_calls=0` in the container).
- [x] V1 to V4 pass against the real store. Entry 7 (they passed against the ingested store); Entry 10 (the full suite inside the container).
- [x] `pytest` is green inside the container: 462 passed, 10 xfailed. Entry 17; earlier runs in Entries 10 and 13.
- [x] `PROMPT_LOG.md` covers every phase and every real debugging episode. The Summary table: Entries 0 to 15 and Debug 1.
- [x] The demo video is in `demo/` and under 100 MB: 14.5 MB, 86 s, 9 scenes (Entry 19). Fer watched the earlier full run, all 8 scenes passed (Entry 15); scene 9 was added in Entry 18.
- [x] No `GUIA` comments or `TODO(Fer)` left: `grep -rn "GUIA\|TODO(Fer)" .` Entry 14 (the only hits left are this line and quotes in the log).
