# Security

## Reporting a vulnerability

Please report security problems privately: open the repository's **Security** tab and choose
**Report a vulnerability**. Do not open a public issue for them.

Say what an attacker needs (another local user, a malicious network, a malicious server
response...), what they gain, and the steps or code path. You will get an answer within a week.

Problems in Proton's own libraries (`python-proton-vpn-api-core` and friends) or in
NetworkManager belong upstream with Proton or the NetworkManager project; tell us too if this
app makes them worse.

## Supported versions

Only the latest release gets fixes.

## What the app trusts

- Proton's Python libraries handle sign-in, the session (kept in the system keyring through
  Secret Service), servers and connections. This app never stores your password or tokens.
- The tunnel and the kill switch belong to NetworkManager, so the app crashing, being restarted
  by its crash guard, or quitting never drops them.
- Text that comes from the network (server names, error messages) is shown as plain text.
