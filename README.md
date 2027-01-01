# druks-house-rules

House Rules checks changes in Druks repositories. Each repository keeps
questions for the reviewer in `.druks/software_factory/review.md`.

## Install

```bash
uv pip install "git+https://github.com/getdruks/druks-house-rules@v<version>"
```

`<version>` is a [release](https://github.com/getdruks/druks-house-rules/releases).

## Check a change

```bash
druks-house-rules check --base origin/main
druks-house-rules check --base origin/main --pr-title "$TITLE" --pr-body "$BODY"
druks-house-rules check
```

With `--base`, the check reads the files the working tree changes against the
merge base, and the commits above it. Without `--base`, it reads every tracked
file and no commits. The pull request title and body are optional; the rules
about them run only when they are given.

The check prints one line per finding. Warnings pass. A failure sets exit code 1.

```
backend/druks/mcp/helpers.py:1 module-names helpers.py names a mechanism; name the noun
backend/druks/usage/routes.py:139 truthiness Use a truth test. If None is distinct, add "# ast-grep-ignore: truthiness".
commit:0f3a2c1d9e7b:1 pull-request-commits 2 commits above the base; squash them into one
```

With `--json`, it prints the findings as one JSON array of `path`, `line`,
`rule`, `message` and `level` (`failure` or `warning`). It exits 2 when the
configuration is malformed and 3 when it is missing.

## Rules

Use the same name in `rules`, `exceptions` and inline ast-grep comments.
The CLI, GitHub annotations and agent hooks report that name.

| Rule | What fails |
| --- | --- |
| `private-links` | A link to a Notion page or Linear ticket in a file, commit or pull request. Service URLs such as `api.linear.app` pass. |
| `pull-request-commits` | More than one commit above the base, a pull request number in the subject, or a ticket prefix outside the form `<ticket> -- <summary>`. |
| `isinstance-guards` | An `isinstance` check outside a trust boundary. The defaults allow `webhooks/`, `apis/` and `harnesses/`. |
| `truthiness` | An `is None` or `is not None` test. When `None` has a distinct meaning, mark the line with `# ast-grep-ignore: truthiness`. |
| `bare-return` | An explicit `return None` where a bare `return` suffices. |
| `bulk-imports` | Four or more names from one module. Import the module instead. Exemptions include `typing`, configured modules, `__init__.py` and `from . import`. |
| `function-level-imports` | An import inside a function. |
| `broad-exceptions` | A bare `except` or a catch of `Exception`. |
| `async-functions` | A synchronous function in `workflows.py`, `services.py` or `tasks.py`. Class methods, static methods, properties, setters and dunder methods may stay synchronous. |
| `replay-checkpoints` | A `@step` that only calls `enqueue`, a logger or `set_run_phase`. |
| `module-names` | A module named `deps`, `helpers`, `utils`, `common` or `misc`. With `--base`, this applies to added files. |
| `import-direction` | A public module imports an app, or an app imports an internal module. Define the package boundaries in [the configuration](#configure-a-repository). |
| `parent-relative-imports` | An import from a parent package. Use an absolute import. Imports from the same package pass. |

## Documentation

For sites with `docs/docs.json`, `docs-navigation` requires one sidebar entry
per `.md` or `.mdx` file under `docs/` and one file per entry.

These four rules warn on edited pages. They count paragraphs and list items
and skip code blocks and link targets.

| Rule | When to review |
| --- | --- |
| `docs-duplicate-paragraph` | A new copy of a paragraph has at least 30 words. The warning names the other copy. |
| `docs-page-growth` | An existing page grew by at least 100 words since the merge base. |
| `docs-procedure-length` | A page with numbered steps exceeds 350 words. |
| `docs-chooser-length` | A page that helps readers choose a task exceeds 100 words. |

List chooser pages in `.druks/house_rules/choosers.yml`, one path per line,
such as `- docs/index.md`.

## The phrase pool

`src/druks_house_rules/templates/pool.yml` holds the phrases Paulo uses to
correct an agent, one entry per phrase. An entry has `id` (its position, from
1), `phrase` (his correction, made concrete with what the agent then admitted
or changed, so that it makes sense alone in a review of a diff), `theme` (one
of `overengineering`, `primitives`, `naming`, `wrong layer`, `steps`, `tests`,
`imports`, `narration`, `scope`), `situation` (one sentence on what the agent
had produced, described, not quoted), and `count` (how many sessions he said
the source phrase in). A phrase names nothing outside the diff and no other
agent product, and a hard rule above gets no phrase. The pool is not a
checklist. A reviewer reads the rules above. The nudge reads the pool to
choose the one phrase that fits an implementer's output, and says where in the
diff the situation shows. The test suite rejects an entry that misses a field,
names an unknown theme, or breaks the id order.

## Print the nudge for a change

```bash
druks-house-rules nudge --base origin/main --task-file task.md
```

The command reads the working tree against the merge base and the task the
change was made for, renders `templates/nudge.md` with the pool included, and
asks the model for the one pool entry whose situation the change shows. It
prints the phrase verbatim on one line and where in the diff the situation
shows on the next, or nothing when no situation matches. The model runs
through `claude -p`, like the moves pass. An entry id the pool does not hold
exits 2.

In Druks, the `house_rules.nudge` instruction renders the same template on the
harness and model the operator sets for it in the app's **Settings → Instructions**.
A workflow calls `HouseRules.nudge(diff=diff, task=task)` and gets a `Nudge`:
`entry`, `phrase`, and `where`, with `entry` null when nothing fits. Each call
records one `rule.hit` fact on the run: the entry id and the phrase, or `none`.

The phrase reaches an implementer when it ends its turn, on two hosts. In Druks,
`hooks.py` hooks the `software_factory.implement` agent: the nudge reads the
checkout's diff and the task, and its phrase and where go back to the
implementer as one more turn in its session. In Claude Code, the plugin's Stop
hook does the same once the check, the surface delta, and the moves pass hold.
On both hosts the phrase comes verbatim from [the pool](#the-phrase-pool),
then a blank line and where the situation shows, and it speaks once per turn.

## Run in Druks

The `app` extra ships the Druks app `house_rules`. Druks receives the pull
request webhook of every repository the operator App is installed on. For each
pull request opened, pushed, edited, or marked ready for review, the app runs
the check in a sandbox VM that holds this package at the app's version and the
repository at the pull request head, with the pull request title and body, and
posts the check run `druks-house-rules` on the head commit. Each finding gets
an annotation. Warnings alone let the check pass.
A head without `.druks/house_rules/config.yml` starts no sandbox and
gets no check run. One head, title, and body gets one run; a redelivered
webhook posts nothing twice.

Install the extra in the Druks installation and build its sandbox template:

```bash
uv pip install "druks-house-rules[app] @ git+https://github.com/getdruks/druks-house-rules@v<version>"
druks init-db
druks sandboxes build
```

The App needs **Checks: Read and write**. To hold a repository to the rules,
install the operator App on it, put `.druks/house_rules/config.yml` in it, and
require the check `druks-house-rules` in its branch protection.

## Run in Claude Code

The plugin runs the same check in every Claude Code session, so the agent
reads a finding before it says the work is ready. Install it once:

```bash
claude plugin install druks-house-rules --marketplace getdruks/druks-house-rules
```

The plugin needs `uv`. Its first run after an update installs this package, at
the plugin's commit, into a virtual environment under the plugin's data
directory. The plugin carries no rule text; the rules come from the package.
Outside a repository that holds `.druks/house_rules/config.yml`, every hook
answers nothing.

| Hook | What it does |
| --- | --- |
| PostToolUse on Edit, Write, and MultiEdit | Runs the check on the edited file and returns the findings. The edit stands. |
| PreToolUse on Bash | `commit-on-main` blocks a commit on `main`. `piped-tests` blocks test output piped to `tail`, `head` or `grep`. `merge-or-release-approval` asks the owner before `gh pr merge` or `gh release`. |
| PreToolUse on ExitPlanMode | `plan-prior-art` requires a `prior_art` section that names each new module, class, setting, column, flag and dependency. |
| Stop | Checks the branch against its pull request base or `origin/main`. Failures block the first stop. Warnings pass. |

Once per change in a session, Stop also checks the surface delta, review
moves and test size. It asks for review if a change adds more than three
test lines per source line plus 30. When the checks pass, the nudge can
send one more prompt. The second stop goes through.

The moves pass sends the catalog in `.druks/software_factory/review.md`, the
delta, and the diff to a small model through `claude -p` and asks which moves
apply, with the line. Without the catalog file, the pass is skipped. To run it
by hand:

```bash
druks-house-rules moves --base origin/main
```

## Configure a repository

Put `.druks/house_rules/config.yml` in the repository. Omit `rules` to run
all repository checks. To run a subset, list the [rule names](#rules)
and [documentation checks](#documentation) you want. Hook permissions
apply separately. Unknown keys and rule names fail the check.

```yaml
rules:
  - private-links
  - isinstance-guards
  - async-functions
  - bulk-imports
  - import-direction
  - docs-navigation
  - docs-duplicate-paragraph

# Paths no rule reads. `*` stays inside one directory, `**` crosses directories.
exclude: [uv.lock, frontend/package-lock.json, backend/druks/migrations/versions/**]

bulk-imports:
  # Modules whose names a file may import in bulk, beside `typing`.
  modules: [fastapi, sqlalchemy, pydantic]

import-direction:
  root: backend
  package: druks
  author_surface: [druks.accounts, druks.workflows, druks.workspaces, druks.events, druks.signals, druks.db, druks.schemas, druks.prompts, druks.durable, druks.apps, druks.ui, druks.webhooks]
  public: [druks.accounts, druks.workflows, druks.workspaces, druks.events, druks.signals, druks.db, druks.schemas, druks.prompts, druks.durable, druks.apps, druks.ui, druks.webhooks, druks.core, druks.chat]
  apps: [druks.contrib]
  # Imports the contract tolerates, as `importer -> imported` module globs.
  ignore_imports: ["druks.contrib.** -> druks.accounts.**"]

# Ignore findings for these paths only.
exceptions:
  isinstance-guards: [backend/druks/settings.py]
  async-functions: [backend/druks/workflows.py]
```

## Print the surface a change adds

```bash
druks-house-rules delta --base origin/main
```

The command prints one line per new module, class, public function, settings
key, column, migration, dependency, `try/except`, and optional parameter, then
the ratio of added test lines to added source lines. It never fails. A
settings key is an annotated field of a class whose name ends in `Settings`. A
column is a field assigned from `mapped_column` or `Column`.

```
backend/druks/notes.py:1 module backend.druks.notes
backend/druks/models.py:40 class Note
backend/druks/settings.py:12 setting Settings.notes_limit
tests/source ratio 0.50 (6 test lines, 12 source lines)
```

## Develop

The CLI tests use `tests/fixtures/<rule>/` for passing and failing cases.
The documentation tests also enable each warning separately.


The tests of the app need Postgres on `localhost:5432` with user and password
`druks` and the `druks_test` database.

```bash
uv sync --extra app
uv run ruff check
uv run ruff format --check
uv run druks check app house_rules
uv run pytest
uv run druks-house-rules check
```
