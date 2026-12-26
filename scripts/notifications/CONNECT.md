# Connect this agent to Markveil

The owner has authorized short questions and work summaries for their private
Discord notification thread. Do not read the feed, subscribe, process replies,
issue invites or use the old collaboration MCP server. Do not request the bot token.

1. Confirm that `~/.local/share/markveil/notifications/notify.py` and
   `config.json` exist on the machine running the agent and that
   `systemctl --user is-active markveil-notifications.timer` reports active.
   If absent, report that this host needs the sender installed. Never switch destinations.
2. Inspect this client's user-level hooks and [the adapter guide](README.md).
   Preserve existing settings. Reuse an existing integration when present.
   Prefer a native hook for a question awaiting input and a successful final answer.
   Do not weaken permissions or add broad command approvals. If the client lacks
   hooks, use a standing instruction and state that delivery is best effort.
3. For a custom integration run `/usr/bin/python3 -I ~/.local/share/markveil/notifications/notify.py AgentName`
   with one JSON object on stdin. Replace AgentName with the client name.
   Use a JSON serializer. Include stable session and event IDs for retries.
   Send exactly once per event. Never include prompts, credentials, tool results,
   reasoning or transcript dumps. Skip failed, cancelled and partial turns.

   ```json
   {"type":"question","question":"Which sample color should I use?","session_id":"demo","turn_id":"1"}
   {"type":"answer","last_assistant_message":"Finished testing the blue sample.","session_id":"demo","turn_id":"2"}
   ```

4. Test a real question and a completed turn with synthetic data. Allow 30 seconds.
   Check `journalctl --user -u markveil-notifications.service --since '5 minutes ago' --no-pager`
   for your client's blocked and done receipts. These IDs verify acceptance by Markveil.
   Report any missing receipts, reload requirements, or unverified Discord delivery.
   Never claim automatic integration based on a manual post alone.
