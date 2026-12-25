# Keep the evidence out of the agent's reach

By default the run records and their checkpoints live in your own account. A process running as you,
which includes a command the agent runs without a sandbox, can delete a run together with its
checkpoints, and nothing then lists it. Two small services close that gap when they run
**under another account or on another machine**:

| Service | Keeps | Shows |
|---|---|---|
| Recorder | its own copy of both ledgers, signed with its own key | a run or records that were removed or rewritten here |
| Model gateway | its own signed ledger of every model request and reply; it holds the provider key | a model call the record left out, one it invented, and one it altered |

You can use either alone. Running them in your own account is fine for trying them out, but then
they protect nothing: whatever can delete your records can delete theirs. No check can tell where
they run, so `/verify` always lists this among what it cannot catch.

## 1. Pick the place

- **Another machine** (strongest): any computer the agent's machine can reach. Use TLS (step 5).
- **Another account on this machine**: a standard account without administrator rights. The agent's
  account must not be an administrator either, or it can read and delete the other account's files.

Install the SDK there. Do steps 2 to 4 signed in as that account (on Windows,
`runas /user:NAME powershell` opens a shell as it). `D:/evidence` stands for a folder only that account can open.

## 2. Make the tokens

```powershell
python -c "import pathlib, secrets; d = pathlib.Path('D:/evidence'); d.mkdir(exist_ok=True); [(d / n).write_text(secrets.token_hex(32)) for n in ('append', 'read', 'client', 'gateway-read')]"
```

`append` lets the agent add records, never change or remove one. `client` lets it make model calls.
`read` and `gateway-read` only read.

## 3. Start the recorder

```powershell
python -m nailong_agent_sdk.observability.recorder --directory D:/evidence/recorder --port 7411 --append-token-file D:/evidence/append --read-token-file D:/evidence/read --verify-records
```

It prints one line of JSON. Keep the `public_key` value for step 4.

## 4. Start the model gateway

Put the provider's API key in `D:/evidence/provider-key`, and **remove it from the agent's
account** (its environment, `.env`, and `/login`). While the agent's account still has the key, a call
can go around the gateway and neither ledger shows it.

```powershell
python -m nailong_agent_sdk.observability.model_gateway --directory D:/evidence/gateway --port 7412 --upstream https://api.example.com/v1 --upstream-key-file D:/evidence/provider-key --client-token-file D:/evidence/client --read-token-file D:/evidence/gateway-read
```

`--upstream` is the address you would otherwise give as `base_url`. For Anthropic add
`--upstream-key-header x-api-key`. The gateway keeps every prompt and reply so it can compare the
text; `--no-bodies` keeps digests only, and then a forged answer whose digests are right is not found.

## 5. Tell the CLI

In your own account, save the two public keys and copies of the four token files in a folder, then
write a settings file such as `C:/Users/you/evidence/profile.json`. Use absolute paths:

```json
{
  "since_utc": "2026-01-01T00:00:00Z",
  "recorder": {
    "host": "127.0.0.1",
    "port": 7411,
    "append_token_file": "C:/Users/you/evidence/append",
    "read_token_file": "C:/Users/you/evidence/read",
    "public_key_file": "C:/Users/you/evidence/recorder.pub",
    "signer_id": "recorder"
  },
  "model_gateway": {
    "url": "http://127.0.0.1:7412",
    "read_token_file": "C:/Users/you/evidence/gateway-read",
    "public_key_file": "C:/Users/you/evidence/gateway.pub"
  }
}
```

Set `since_utc` to now. Runs that began earlier were never sent, and without it they fail the check.

Then in `~/.config/nailong/config.toml` (a project's own file cannot set this):

```toml
evidence_profile = "C:/Users/you/evidence/profile.json"
base_url = "http://127.0.0.1:7412"
```

and give the CLI the `client` token where the API key was. If `base_url` does not lead to the
gateway, the CLI refuses to start. It also refuses when a service is down; set
`"require_recorder": false` to let runs go on without the recorder.

**On another machine**, start both services with `--host 0.0.0.0 --tls-cert CERT --tls-key KEY`, use
`https://` for the gateway, and set `tls_ca_file` in both sections (for the recorder also
`tls_server_hostname` when the certificate names another host). Plain connections to another machine
are refused, because tokens and prompts would cross the network in the clear.

## 6. Check it

`/verify` and `/verify runs` now also:

- report a run the recorder or the gateway holds that is missing here;
- name a run that retention removed while the recorder still holds it, since a program in your
  account could have signed that removal;
- compare the model calls in both directions, and count calls that named no run;
- say `assurance: witnessed` when the recorder confirmed the run.

To check without trusting the agent's account at all, run this from the other account, with a
settings file there that names the same services:

```powershell
nailong-agent-sdk-dev verify-run-evidence RUN_ROOT RUN_ID D:/evidence/profile.json
```

`RUN_ROOT` is the project's `.nailong/workspace` folder, given by the same path the agent uses.

## What this does not show

- Work that made no model call and was never sent to the recorder.
- A program with the `append` or `client` token adding records or calls of its own. It cannot remove any.
- A program in your account editing `config.toml` to switch the setting off. New runs then stop
  arriving; what was already sent stays. Checking from the other account avoids relying on that file.
- Anything, if the other account or machine is itself compromised.
