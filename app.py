import os
import time
import requests
from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler
from dotenv import load_dotenv

load_dotenv()

app = App(token=os.environ["SLACK_BOT_TOKEN"])

INVOKE_URL = os.environ["NEO4J_INVOKE_URL"]

# --- OAuth2 token cache ---
_token: str | None = None
_token_expiry: float = 0


def get_token() -> str:
    global _token, _token_expiry
    if _token and time.time() < _token_expiry - 60:
        return _token
    resp = requests.post(
        "https://api.neo4j.io/oauth/token",
        json={
            "client_id": os.environ["NEO4J_CLIENT_ID"],
            "client_secret": os.environ["NEO4J_CLIENT_SECRET"],
            "grant_type": "client_credentials",
        },
        headers={"Content-Type": "application/json"},
        timeout=10,
    )
    resp.raise_for_status()
    data = resp.json()
    _token = data["access_token"]
    _token_expiry = time.time() + data.get("expires_in", 3600)
    return _token


def to_slack(text: str) -> str:
    """Convert standard Markdown to Slack mrkdwn format."""
    import re
    # Headings → bold
    text = re.sub(r"^#{1,3} (.+)$", r"*\1*", text, flags=re.MULTILINE)
    # **bold** → *bold*
    text = re.sub(r"\*\*(.+?)\*\*", r"*\1*", text)
    return text


def ask_neo4j(question: str) -> str:
    resp = requests.post(
        INVOKE_URL,
        json={"input": question},
        headers={"Authorization": f"Bearer {get_token()}", "Content-Type": "application/json"},
        timeout=60,
    )
    resp.raise_for_status()
    data = resp.json()

    # Extract the final text answer from the content blocks
    for block in reversed(data.get("content", [])):
        if block.get("type") == "text":
            return to_slack(block["text"])

    return "No answer returned from the graph agent."


# --- Slack event handlers ---

@app.event("app_mention")
def handle_mention(event, say):
    text = " ".join(w for w in event["text"].split() if not w.startswith("<@"))
    thread_ts = event.get("thread_ts", event["ts"])

    say(text="_Querying Neo4j..._", thread_ts=thread_ts)
    try:
        reply = ask_neo4j(text)
    except Exception as e:
        reply = f"Error: {e}"
    say(text=reply, thread_ts=thread_ts)


@app.event("message")
def handle_dm(event, say):
    if event.get("channel_type") != "im" or "bot_id" in event:
        return
    text = event.get("text", "").strip()
    if not text:
        return

    say(text="_Querying Neo4j..._")
    try:
        reply = ask_neo4j(text)
    except Exception as e:
        reply = f"Error: {e}"
    say(text=reply)


if __name__ == "__main__":
    handler = SocketModeHandler(app, os.environ["SLACK_APP_TOKEN"])
    print("Neo4j Slack Bot is running! Press Ctrl+C to stop.")
    handler.start()
