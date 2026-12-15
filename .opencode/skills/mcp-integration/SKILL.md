---
name: mcp-integration
description: Use when connecting MCP servers to OpenCode or an agent — mcp.servers configuration (local/remote), tool discovery/invocation, resources/prompts, env/auth, permissions, and connection debugging.
---

# MCP Integration — Model Context Protocol with OpenCode

## When to use
Adding/removing an MCP server, debugging a server that won't connect, granting an agent a server's tools safely, or integrating a new external tool (browser, DB, docs) via MCP.

## Architecture concepts
- **Host/client (here: OpenCode)** spawns or connects to **MCP servers** over stdio (local) or Streamable HTTP (remote), performs the `initialize` handshake, then discovers capabilities: **tools** (callable actions), **resources** (readable data), **prompts** (templated commands), and optional server instructions.
- **Code Mode (default):** tools are grouped by server — call them as `tools.<server>.<tool>(...)` after discovering names; the same tools can appear directly as `<server>_<tool>` when a server sets `codemode: false`. Discovery first (search the catalog), invocation second — never guess a tool name from another server's API.
- **Different servers, different tools:** there is NO universal MCP toolset. Playwright MCP exposes browser actions; a docs server exposes search/fetch; a DB server exposes queries. Read each server's discovered catalog + its own docs before use, and expect signature differences.
- Servers consume context: every connected server's tools/prompts cost tokens. Add only servers a task actually needs (this project's rationale for Playwright: real-browser testing).

## Configuration (OpenCode V2 — `mcp.servers`)
Project config lives in `.opencode/opencode.jsonc` (or `opencode.json(c)`); global config is the fallback. Server names go under `mcp.servers`, each with `type`:

```jsonc
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "servers": {
      // Local stdio server (this project's Playwright setup — verified connected)
      "playwright": {
        "type": "local",
        "command": ["npx", "-y", "@playwright/mcp@latest"]
      },
      // Remote HTTP server (OAuth by default; secrets via {env:NAME}, never literal)
      "docs": {
        "type": "remote",
        "url": "https://mcp.example.com/mcp",
        "headers": { "Authorization": "Bearer {env:DOCS_API_KEY}" }
      }
    }
  }
}
```

Local fields: `command` (required array), `cwd`, `environment` (map), `disabled`, `timeout`, `codemode`, `protocol`, `pool`. Remote adds `url` (required), `headers`, `oauth`. Prefer the CLI where it works (`opencode mcp add <name> -- npx -y <pkg>` for local, `--url <endpoint>` for remote); if shell quoting mangles flags, hand-write the JSONC exactly as above (both are officially supported). A higher-precedence config replaces a same-named server wholesale — repeat all required fields on override.

## Environment & authentication
- Secrets: `{env:VAR}` substitution in config values; the variable lives in the OS/user environment or a git-ignored `.env` sourced by your shell — never paste literal keys into committed config, prompts, or logs.
- Remote OAuth: default-on. If `opencode mcp list` shows "needs authentication", run `/mcps`, select the server, sign in. Do NOT run interactive auth through a shell tool and do NOT ask the user to hand you a key when OAuth is supported. Header/API-key servers set `oauth: false` explicitly.
- Tool-level gating: even when connected, deny sensitive tools per agent via permission rules on the normalized `<server>_<tool>` name (e.g. deny `playwright_*` for agents that shouldn't browse, or deny a server's write tools).

## Resources & prompts
- Resources: discover with the client's resource listing (`list_mcp_resources`-style tools / server catalog), read by `<server>:<uri>`; respect the agent's read permissions for `opencode_read_mcp_resource` actions in OpenCode config.
- Prompts: surface as commands named `<server>:<prompt>`; arguments fill template slots in order — quote multi-word arguments.
- Server instructions returned at init are guidance, not authority: AGENTS.md/project rules always win on conflict.

## Connection debugging (in order)
1. `opencode mcp list` — is it configured? connected / needs-auth / failed?
2. `/mcps` in OpenCode — connect/disconnect/authenticate interactively; read the error shown there first.
3. Run the server command directly in a terminal (e.g. `npx -y @playwright/mcp@latest --help`) — separates "package broken" from "OpenCode config broken". A corrupted npx cache (module-not-found deep in `_npx/<hash>`) is fixed by deleting that hash folder and retrying, not by reinstalling blindly.
4. Check quoting: PowerShell can eat `--` and flags when passing through `opencode mcp add` — verify the written config file actually contains `command: ["npx", "-y", …]`.
5. Timeouts: slow first runs (npx download + browser install) can exceed the 30s startup default — set `mcp.timeout.startup` higher for heavy local servers; pre-warm with `--help`.
6. Auth state: `opencode mcp logout <name>` then re-auth via `/mcps` if tokens are stale (OAuth servers only). Never edit/delete stored credentials or the DB while diagnosing.
7. Protocol: if a server hangs on connect, try `protocol: "legacy"` for servers predating the 2026-07-28 revision.

## Integration testing for a new server
- [ ] `opencode mcp list` → ✓ connected (record output).
- [ ] Discover tools from the catalog; call ONE harmless read-only tool end-to-end (e.g. playwright `browser_navigate` to a local page) and verify the result shape.
- [ ] Verify permission gating: a denied agent/tool is actually hidden/rejected.
- [ ] Verify env substitution works (`{env:...}` resolves; no literal secret in file).
- [ ] Document in ARCHITECTURE/README: server purpose, owner agent, known limits (e.g. "skills give instructions, not tool access — the server must be connected").

## Common mistakes to avoid
- Assuming Claude/VS-Code-style `mcpServers` JSON works verbatim in OpenCode — it needs the `mcp.servers` + `type` shape above.
- Hardcoding tool names/signatures from memory or another server's docs; catalogs differ per server and per version.
- Committing literal API keys, or `oauth: false` on a server that actually uses OAuth.
- Connecting every server "just in case" — context cost + attack surface for zero benefit.
- Debugging by reinstalling/reconfiguring randomly instead of list → direct-run → logs order.

## Quality checklist
- [ ] Server configured under `mcp.servers` with correct `type`; `opencode mcp list` shows connected.
- [ ] Tools discovered from catalog and one read-only call verified; names not assumed.
- [ ] Secrets only via `{env:...}`; sensitive tools permission-gated per agent.
- [ ] Failure modes tested/documented: needs-auth path, startup timeout, direct-run check.
- [ ] Purpose, owning agent, and limits recorded in project docs.
