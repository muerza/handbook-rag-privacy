# Handbook RAG with a local privacy layer

<!-- GUIA: Este README es lo primero que ve el revisor. Llenalo AL FINAL,
     con comandos que YA probaste en un clon limpio.
     Borra todos los comentarios GUIA antes de entregar. -->

TODO(Fer): two sentences. What it does, and the one thing that makes it safe.

## Demo

TODO(Fer): link to the video in `demo/`.

## Quickstart with Docker

```bash
# TODO(Fer): the exact commands, tested on a fresh clone
```

No API key is needed. The LLM is mocked by default.

## How it works

TODO(Fer): paste the flow diagram from `SPEC.md`, section 4, as built.

## The privacy layer

TODO(Fer): keep it short.

- What it blocks
- Where it runs, and why the LLM is never reached
- What gets redacted, and when
- How to check it yourself (the command and the log line)
- Known limitations

## Example output

### A normal question

```text
TODO(Fer)
```

### A blocked question

```text
TODO(Fer)
```

## Tests

```bash
# TODO(Fer)
```

## Project structure

```text
TODO(Fer)
```

## How AI was used

See [PROMPT_LOG.md](PROMPT_LOG.md). The design is in [SPEC.md](SPEC.md).

## Trade-offs and next steps

Next steps:

- Semantic privacy guard. The current guard matches keywords and patterns, so paraphrase, encodings and other languages get past it (`SPEC.md` 6.5). Next: embed the question with the same local model and compare it to a set of example SSN requests, blocking above a calibrated similarity. It stays local, so no question leaves the machine.

- Summarization of Section 5. Section 5 is one block repeated 94 times. This version removes the copies and treats the text as data; a summary command over the deduplicated text is out of scope (see `SPEC.md`, S6).

TODO(Fer): trade-offs.
