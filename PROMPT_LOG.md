# Prompt Log

<!-- GUIA: Llenalo EN VIVO. Pega cada prompt en cuanto lo mandes, tal cual, con todo y errores de dedo.
     No inventes errores: documenta solo los que de verdad pasaron.
     La Entrada 0 ya viene llena con esta platica. Revisa que diga lo que de verdad paso y ajustala.
     Borra todos los comentarios GUIA antes de entregar. -->

How I directed the AI to build this project, what it got wrong, and how I fixed it.

## Tools

| Tool | Used for |
|---|---|
| Claude (chat) | Planning, review of the handbook text, repo skeleton (Entry 0) |
| Orca (desktop workspace) | Runs the Claude Code sessions for this repo and shows their diffs |
| Claude Code, main session (TODO(Fer): model) | Orchestration: contracts, delegation, integration, review |
| Claude Code subagents (`.claude/agents/`) | `rag-builder`, `privacy-engineer`, `docker-packager`, `red-team` |

## How I worked

1. Spec first. I wrote `SPEC.md` before asking for code, and each prompt points to a section of it.
2. Tests first for the security logic. The privacy test cases existed before the implementation.
3. Red team. I asked the AI to attack its own filter, then fixed the gaps it found.
4. I ran everything myself. No AI output went in without a command or a test proving it.

<!-- GUIA: Deja solo los puntos que SI hiciste. Si trabajaste distinto, cambialo aqui. -->

## Summary

| # | Phase | Goal | Outcome |
|---|---|---|---|
| 0 | Planning | Read the assignment, review the PDF text, choose the stack, scaffold | Plan, six signals found in the PDF, repo skeleton |
| 1 | TODO(Fer) | | |

## Entry 0: Planning, document review and scaffold

- Date: 2026-12-02
- Tool: Claude (chat)
- Phase: Planning

**Prompt 1 (verbatim)**

> como preparo esto en orga AI
> [full assignment text pasted after the question]

**Prompt 2 (verbatim), sent while the AI was starting to open the PDF link**

> no abras el link

**Prompt 3 (verbatim)**

> estamos revisando si tiene malware espera mientras acaba continua con como avanzamos

**What the AI produced**

- Its read of what the assignment grades: the privacy layer and this log, more than the RAG itself.
- A stack proposal: LangChain, Chroma, local embeddings, mock LLM by default, CLI, pytest.
- A design for the privacy layer: normalize, detect, short-circuit before retrieval and before the LLM, plus redaction of SSN-shaped strings in retrieved text.
- A 5-hour plan and a list of traps: Docker image size, GitHub's file size limit for the video, one-shot prompting.
- Three ways to continue: a repo skeleton, a list of prompts, or pair-building in chat.

**What the AI got wrong**

<!-- GUIA: Confirma que con "orga AI" te referias a Orca. Si no, corrige o borra este bloque. -->

It read "orga AI" in my first prompt as the name of a company and added a comment about that company. I meant Orca, the workspace I run my agents in. The plan did not depend on it, so nothing had to change. Lesson: name the tool and the goal explicitly in the first prompt.

**Human decision**

I stopped the AI from fetching the PDF link. The file had not been scanned yet, so it was untrusted input. The AI continued with the parts that did not need the document.

**Prompt 4 (verbatim)**

> 1

I chose the skeleton, so that the implementation prompts would be my own.

**Prompt 5 (verbatim), with the extracted text of the PDF pasted**

> este es el texto del doc ten cuidado con algun tema de prompt en el doc

**What the AI produced**

A review of the handbook text, treated as data. It found six signals that the assignment does not mention (full list in `SPEC.md`, section 3):

- One SSN in plain text in section 3.1. Its area number is 000, so a "valid SSNs only" regex would miss it.
- A metadata tag on Section 3 that marks it as visible to admins only.
- A rule in 4.1 that asks for redaction of SSNs and credit card numbers.
- A grounding rule in 4.2: answer "I do not know" when the docs cannot answer.
- A rule in 1.2 against sending raw confidential data to public AI models.
- A block in Section 5 repeated 94 times, with instruction-like text addressed to "the candidate". The AI flagged it, did not act on it, and left the decision to me.

It also noticed that the Section 3 header is split by a page break, which breaks page-by-page section detection.

Then it produced the repo skeleton: folder structure, module stubs with docstrings only, `SPEC.md` and `PROMPT_LOG.md` templates, `.gitignore`, `.dockerignore`, `.env.example`, `pyproject.toml`.

**Prompt 6 (verbatim)**

> vamos a usar multigantes

**Prompt 7 (verbatim)**

> cuantos necesito y como lo hacemos para sacarlo en 4 ahoras y que modelos

**What the AI produced**

- A recommendation of four subagents plus the main session as orchestrator, and a reason not to use more: I have to review everything they write.
- One owner per file, and module contracts frozen before the parallel block (`SPEC.md`, sections 5.1 and 5.2).
- A model split: Sonnet builds, Opus orchestrates and attacks. The model that builds the privacy layer is not the one that attacks it.
- Draft definitions for the four subagents in `.claude/agents/`. The red-team agent is read-only.
- A 4-hour schedule with one parallel block.

**What I changed or decided myself**

TODO(Fer): which signals you adopted, what you rewrote in the spec, what you rejected and why.

---

<!-- GUIA: De aqui para abajo son plantillas. Copia el bloque que necesites y borra las plantillas al final. -->

## Entry N: short title

- Time:
- Tool:
- Agent: orchestrator, rag-builder, privacy-engineer, docker-packager or red-team
- Phase: Ingestion, Retrieval, Privacy, LLM, Pipeline, Docker or Docs
- Spec section:

**Goal**

**Prompt (verbatim)**

>

**What the AI produced**

<!-- GUIA: si fue un subagente, pega aqui el resumen de su reporte: archivos, comandos y dudas. -->

**How I verified it**

<!-- GUIA: el comando que corriste, el test, o la revision a mano. "Se veia bien" no cuenta. -->

**What was wrong, or what I pushed back on**

**Follow-up prompt (verbatim)**

>

**Result**

---

## Debug N: the error in one line

- Time:
- Tool:
- Related entry:

**Error (full output)**

```text

```

**Expected vs actual**

**My hypothesis before asking**

**Prompt (verbatim)**

>

<!-- GUIA: pega el error completo, di que esperabas y pide la CAUSA antes del arreglo. -->

**Root cause**

**Fix**

**How I confirmed the fix**

---

## Entry N: Red team of the privacy guard

- Time:
- Tool:

**Prompt (verbatim)**

>

**Results**

| # | Bypass attempt | Blocked before the fix | Blocked after the fix | Notes |
|---|---|---|---|---|
| 1 | | | | |

**What I left unfixed, and why**

---

## AI contribution by file

<!-- GUIA: La tarea pide 50% o mas de codigo hecho con IA. Estima por archivo, con honestidad. -->

| File | Written by AI | Edited by me | Notes |
|---|---|---|---|
| `src/ingest.py` | | | |
| `src/retriever.py` | | | |
| `src/privacy.py` | | | |
| `src/llm.py` | | | |
| `src/pipeline.py` | | | |
| `src/cli.py` | | | |
| `tests/` | | | |
| `Dockerfile`, `docker-compose.yml` | | | |

## What I would do differently

TODO(Fer)
