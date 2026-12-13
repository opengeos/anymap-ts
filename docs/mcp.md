# Model Context Protocol (MCP) Server

`anymap-ts` ships a built-in, zero-dependency **Model Context Protocol (MCP)** server (`anymap-ts-mcp` / `anymap-ts mcp`) so AI assistants such as **Claude Desktop**, **Claude Code**, **Cursor**, **Antigravity**, and **VS Code Copilot** can discover backends, build interactive maps across all 16 engines, author layers, save `.anymap.json` projects, export standalone HTML/PNG/SVG/PDF files, and serve live browser previews.

## Quick Start

Install `anymap-ts` and launch the MCP server over standard I/O (`stdio`, default) or loopback HTTP:

```bash
# Default stdio transport (used by MCP desktop & IDE clients)
anymap-ts-mcp

# Equivalent CLI subcommand or module invocation
anymap-ts mcp --transport stdio --workspace /path/to/your/project
python -m anymap_ts.mcp_server --workspace /path/to/your/project

# Loopback Streamable HTTP transport (http://127.0.0.1:8765/mcp)
anymap-ts-mcp --transport http --host 127.0.0.1 --port 8765
```

## Client Configuration

### Claude Desktop / Cursor / Antigravity (`mcpServers`)

```json
{
  "mcpServers": {
    "anymap-ts": {
      "command": "anymap-ts-mcp",
      "args": ["--workspace", "/path/to/your/project"]
    }
  }
}
```

Using `uvx` without a global install:

```json
{
  "mcpServers": {
    "anymap-ts": {
      "command": "uvx",
      "args": ["--from", "anymap-ts", "anymap-ts-mcp", "--workspace", "/path/to/your/project"]
    }
  }
}
```

### Claude Code

```bash
claude mcp add anymap-ts -- anymap-ts-mcp --workspace "$(pwd)"
```

### VS Code (`.vscode/mcp.json`)

```json
{
  "servers": {
    "anymap-ts": {
      "type": "stdio",
      "command": "anymap-ts-mcp",
      "args": ["--workspace", "${workspaceFolder}"]
    }
  }
}
```

## Available Tools

| Tool | Purpose |
|------|---------|
| `list_backends` | List all 16 mapping backends and their capability matrices |
| `recommend_backend` | Recommend engines matching required capability flags (e.g. `["globe_3d", "offline_bundle"]`) |
| `list_basemaps` | Search available `xyzservices` and built-in basemaps |
| `create_map` | Create a named map widget on any of the 16 supported backends |
| `list_maps` | List all active maps in the current MCP session |
| `delete_map` | Remove a named map from session memory |
| `describe_map_state` | Return sanitized camera, layer, control, and selection state |
| `list_map_actions` | Return JSON schemas for all validated typed actions |
| `apply_map_action` | Validate and apply a typed action (`fly_to`, `fit_bounds`, `add_basemap`, `add_geojson`, `add_tile_layer`, `add_choropleth`, `add_heatmap`, `add_marker`, `add_legend`, `add_layer_control`, `set_visibility`, `set_opacity`, `set_paint_property`, `set_selected_features`, `remove_layer`) |
| `add_layer` | High-level layer authoring (`basemap`, `tile`, `geojson`, `vector`, `choropleth`, `heatmap`, `marker`, `cog`, `pmtiles`, `arcs`, `flow_lines`, `effect_scatter`, `svg_map`, `layer_control`, `legend`) |
| `explore_data` | One-line `explore()` wrapper for GeoJSON, coordinate dicts, or workspace vector files |
| `export_map_html` | Export standalone HTML (inline or saved inside workspace, with secrets redacted) |
| `export_map_image` | Render PNG/JPEG/PDF (Playwright) or native SVG (`D3GeoMap`), with optional inline MCP image block |
| `get_map_spec` | Return the sanitized declarative project spec (`to_dict`) |
| `save_project` | Save a declarative `.anymap.json` project file inside the workspace |
| `load_project` | Load a saved `.anymap.json` project file into the session |
| `start_preview_server` | Start a loopback `127.0.0.1` HTTP server serving live HTML previews of active maps |

## Resources & Prompts

- **Resources**: `anymap://backends`, `anymap://basemaps`, `anymap://actions`, `anymap://maps`, `anymap://maps/{map_id}/state`, `anymap://maps/{map_id}/spec`
- **Prompts**: `create_thematic_map`, `build_3d_globe`, `compare_backends`

## Security Model

- **Workspace confinement**: All file reads and writes (`export_map_html`, `export_map_image`, `save_project`, `load_project`, `explore_data`, `add_layer`) are strictly resolved inside `--workspace` (or `ANYMAP_MCP_WORKSPACE`, defaulting to the current working directory). Always pass `--workspace <project-dir>` when launching from GUI desktop apps whose working directory may be `$HOME` or `/`. Path traversal (`..`), `file://` URLs, SSRF targets (loopback/private/link-local/metadata hosts), and symlink escapes are rejected.
- **Secret protection**: Secret constructor parameters (`api_key`, `access_token`, `subscription_key`, `token`, etc.) are rejected over MCP (configure credentials via environment variables instead), and all HTML/spec exports redact keys by default.
- **Loopback HTTP guard**: `--transport http` binds only to loopback hosts (`127.0.0.1`, `localhost`, `::1`) and rejects non-loopback `Host` or `Origin` headers with HTTP 403 to prevent DNS rebinding and CSRF.

See the [mcp_server API Reference](mcp_server.md) for Python class and function signatures.
