"""Entry point: `python agent.py dev|start|download-files|console`."""

from livekit.agents import cli

from jarvis.agent import server

if __name__ == "__main__":
    cli.run_app(server)
