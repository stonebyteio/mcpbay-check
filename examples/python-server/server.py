"""A minimal MCP server that meets the MCPBay hosting requirements:
Streamable HTTP at /mcp, the port from PORT, starts without any keys."""
import os

from mcp.server.fastmcp import FastMCP

mcp = FastMCP("example", host="0.0.0.0", port=int(os.environ.get("PORT", "8000")),
              stateless_http=True)


@mcp.tool()
def echo(text: str) -> str:
    """Return the text you sent."""
    return text


@mcp.tool()
def weather(city: str) -> str:
    """Needs a key, but only when called: the server still starts without it."""
    key = os.environ.get("WEATHER_API_KEY")
    if not key:
        return "Add your WEATHER_API_KEY in MCPBay → Connections to use this tool."
    return f"(would call the weather API for {city})"


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
