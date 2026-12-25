# Ecosystem Integrations

SolidWriting provides a local automation bridge for the Meshranium ecosystem and
requires explicit user consent for every outgoing action.

## Meshranium MCP integration

- The integration starts a local MCP endpoint only when enabled in settings.
- The app policy in `solidwriting.integrations.meshranium.policy` filters incoming
  tool calls.
- The consent dialog names the requesting app and the capability being granted.
- Users can allow a request once or persist the decision for that app.
- File downloads are confirmed before content is saved to disk.
- Relay traffic uses loopback addresses only and never sends document content
  unless the user initiates the action.

## Design rules

- Keep policy decisions out of widget code so they can be tested without Qt.
- Deny every new capability by default.
- Do not log document text, paths, or consent secrets.
- Keep integration tests focused on protocol behavior and consent state.
