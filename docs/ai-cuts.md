# AI cuts from notes

Fan editors often publish their cut lists and reasoning but not the video.
Pick a model in **Settings**, then **AI** (or set [`ai.model`](configuration.md#ai)), then paste those notes into "AI cut…" on the series
page, or run:

```bash
fanscut recipe ai --series KEY --notes notes.txt
```

The LLM turns them into a schema-2 [cut file](cut-files.md); it's validated
before anything is applied, and every range stays editable afterwards.

If a server of your own needs a key, prefer the `FANSCUT_AI_API_KEY` environment
variable over `ai.api_key` in the file (see
[Secrets](configuration.md#secrets)).

The timeline editor uses the same endpoint for an outline from pasted
chronology notes (see [Timeline cuts](timelines.md)).
