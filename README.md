# MCPBay Check

[![MCPBay check](https://mcpbay.pro/api/check/badge/github/stonebyteio/mcpbay-check.svg)](https://mcpbay.pro/docs/check.html)

Know before you submit: will your MCP server build and start on
[MCPBay](https://mcpbay.pro) hosting?

On every push the check does what the platform does with your repository:

1. **Files.** Finds the Dockerfile MCPBay would build, checks that `CMD` /
   `ENTRYPOINT` use the exec form, validates `mcpbay.json`, and looks for
   symlinks that point outside the repository.
2. **Build.** `docker build` with the folder of the Dockerfile as the context —
   the same context the platform uses.
3. **Start.** Runs the image with `PORT` set, no keys, 512 MB of memory and one
   CPU, like a hosted server.
4. **MCP.** Connects over Streamable HTTP at `/mcp`, runs the handshake and
   lists the tools.

Every failure comes with a link to the fix in the
[MCPBay docs](https://mcpbay.pro/docs/check.html). Runs on your default branch
update a badge you can put in your README, like the one above (here it shows
the example server in `examples/python-server`).

**What a pass means.** The repository meets the hosting requirements, the image
builds and the server starts and answers MCP. Security checks and moderation
happen on MCPBay after you submit, so a pass is not a promise that the server
will be published.

## GitHub Actions

`.github/workflows/mcpbay.yml`:

```yaml
name: MCPBay check
on:
  push:
    branches: [main]
  pull_request:

permissions:
  contents: read
  id-token: write   # lets the check update your MCPBay badge

jobs:
  mcpbay:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v5
      - uses: stonebyteio/mcpbay-check@v1
```

Inputs (all optional):

| Input | Default | |
|---|---|---|
| `path` | repository root | Server folder in a monorepo |
| `dockerfile` | chosen like MCPBay does | The Dockerfile to build, when there are several |
| `static-only` | `false` | Check the files only: no build, no start, no badge update |
| `badge` | `true` | Update the badge from runs on the default branch |
| `start-timeout` | `60` | Seconds to wait for the server to answer |

Output: `ready` — `"true"` or `"false"`.

On a public repository GitHub-hosted runners are free. On a private one the
check uses your Actions minutes: usually a few minutes, mostly the image build.

## GitLab CI/CD

`.gitlab-ci.yml`:

```yaml
include:
  - component: $CI_SERVER_FQDN/mcpbay/mcpbay-check/mcpbay-check@1
```

Inputs: `stage`, `path`, `dockerfile`, `static_only`, `badge`,
`start_timeout` — the same meaning as above. The job needs a runner that can
run `docker:dind` (GitLab.com hosted runners can).

## On your computer

Needs Python 3.11+ and Docker.

```bash
pip install git+https://github.com/stonebyteio/mcpbay-check@v1
cd your-repository
mcpbay-check                    # or: mcpbay-check servers/my-server
mcpbay-check --static-only      # files only, in a second
```

Exit code: `0` ready, `1` not ready, `2` the check could not run (no Docker).

## Keys

A hosted server must start and list its tools without any key; it reads keys
only when a tool is called. The check therefore passes no per-user keys.
Server-wide keys you declare in `mcpbay.json` as required get their value
from a CI variable of the same name when there is one, and a placeholder
otherwise — on MCPBay you enter them once under Environment secrets.

## The badge

The result reaches mcpbay.pro only from runs on the default branch, never from
pull or merge requests. Which repository it is comes from the identity token
GitHub or GitLab issues to the job, so nobody can set the badge of someone
else's repository, and no secret is needed. What exactly is sent and kept:
[Privacy](#privacy).

For a public repository the badge address is
`https://mcpbay.pro/api/check/badge/<github|gitlab>/<owner>/<repository>.svg`
and the check prints the Markdown for it. A private repository gets an
address with a random key instead, so the badge does not reveal its name.

## Privacy

The check itself runs in your CI and sends nothing anywhere. Only the badge
step talks to mcpbay.pro, and only from runs on the default branch.

**What mcpbay.pro receives:** ready or not ready, the code of the first failed
step, the checker version, the branch name, and the identity token GitHub or
GitLab issues to the job. The token names the repository, its owner, the
commit and the account that started the run; a GitLab token also carries that
account's email.

**What we keep:** the repository's id and path, whether it is public, the
branch, the commit, the verdict and when it arrived. We do not keep your code,
logs or environment, nor the account or email of whoever started the run.

**Turn it off:** `badge: "false"` on GitHub, `badge: false` on GitLab, or leave
out `id-token: write` (GitHub). The check still runs; nothing is sent.

**Who is responsible:** Stonebyte LLC (MCPBay), see the
[Privacy Policy](https://mcpbay.pro/privacy.html). To have your repository's
record deleted, write to support@mcpbay.pro.

## Support

Questions and problems: support@mcpbay.pro, or open an issue in this
repository.

## mcpbay.json in your editor

Add the schema and your editor checks the file as you type:

```json
{
  "$schema": "https://mcpbay.pro/schemas/mcpbay.schema.json",
  "env": [
    { "name": "API_KEY", "scope": "user", "isRequired": true,
      "description": "Your key from example.com" }
  ]
}
```

## License

MIT
