# Paca's webhook plugin and the receiver

Paca tells the kit about new Stories, changes and comments through its own plugin
[paca-plugin-webhook](https://github.com/Paca-AI/paca-plugin-webhook), which sends them to
`services/paca_receiver/`. The kit has no plugin and installs none: a person does these steps once, as an
administrator of Paca. They are for Paca v0.24.0 and the plugin v0.2.1.

**Tried** means: done by hand in a trial on a real server. **Read** means: taken from the source of
Paca or of the plugin, and not tried.

In the examples the receiver runs on `receiver.example.com`, port 9890, path `/paca`.

## Steps

1. **A name for the receiver.** Paca's API container has to find the receiver under this name. For a
   private address it has to be a name: Paca ignores addresses in the list of step 4 (read). An IPv4
   address does only when it is public. When the container runtime runs in a virtual machine, the container
   may not reach the VPN address of its host (seen on one machine): try it from inside the container first.

2. **The receiver.** Make a certificate for that name (as a `subjectAltName`), signed by an authority of
   your own if you have no public one. Make a secret, for example with `openssl rand -hex 32`, in a
   file with mode 0600. Fill in `paca` and `paca_receiver` in `workplace.local.toml` ([below](#the-receivers-settings))
   and run `bin/devloop check`: it lists what does not fit in them, in the Paca project and in these
   files. Then start it: `services/paca_receiver/start.sh`, or the unit beside it.

3. **The plugin's files.** The published plugin may send to every host (`*`), and Paca lets such a plugin
   reach no private address (tried). This writes a copy that may send to the receiver only:

   ```sh
   bin/devloop repackage --host receiver.example.com --to ~/paca-webhook
   ```

   It checks each file against the published checksum and changes that one entry of `plugin.json`.
   Then put the files where Paca keeps its plugins, when the plugin is not installed yet. The places are
   read, for the production Compose file with `PLUGINS_STORE=local`; run this in that file's folder:

   ```sh
   mkdir ~/paca-webhook/plugin
   for part in backend-wasm migrations plugin-manifest; do
     tar -xzf ~/paca-webhook/webhook-$part.tar.gz -C ~/paca-webhook/plugin; done
   tar -xzf ~/paca-webhook/webhook-frontend-dist.tar.gz -C ~/paca-webhook
   mv ~/paca-webhook/plugin/webhook.wasm ~/paca-webhook/plugin/backend.wasm
   docker compose cp ~/paca-webhook/plugin api:/plugins/com.paca.webhook
   docker compose cp ~/paca-webhook/dist api:/plugins-frontend/com.paca.webhook
   ```

   and register it with an administrator's API key:

   ```sh
   printf '{"name": "com.paca.webhook", "version": "0.2.1", "enabled": true, "manifest": %s}' \
     "$(cat ~/paca-webhook/plugin/plugin.json)" |
     curl -X POST https://paca.example.com/api/v1/admin/plugins \
       -H "X-API-Key: $API_KEY" -H 'Content-Type: application/json' -d @-
   ```

   An upgrade from Paca's marketplace brings the published `plugin.json` back, with `*` (read).

4. **Let Paca reach a private address** (tried). In the environment of Paca's API service:

   | Setting | Value |
   |---|---|
   | `PLUGIN_FETCH_PRIVATE_HOSTS` | `receiver.example.com`, the same name as in step 3 |
   | `PLUGIN_FETCH_ALLOW_CGNAT` | `true`, only for an address in 100.64/10 (100.64.x.x to 100.127.x.x), as some VPNs use |
   | `SSL_CERT_FILE` | only with an authority of your own: a file that you mount into the API container, with the system's authorities and yours |

   With Compose the first two go into `.env`; `SSL_CERT_FILE` and the mount of its file need an override
   file. Then run `docker compose up -d api`: a `restart` keeps the old values (all read).
   Start Paca's services from a clean environment: Compose takes variables such as `DATABASE_URL` from the
   shell that starts it, and they may take the place of those in `.env` (seen on one machine). Loopback and
   link-local addresses stay refused, whatever you set (read).

5. **The webhook.** In the project's settings, tab Webhooks, add one:
   - Webhook URL: `https://receiver.example.com:9890/paca`
   - Signing secret: the content of the secret file. Paca needs its own `ENCRYPTION_KEY` to keep it (read).
   - Events: exactly **Task created**, **Task updated** and **Comment added** (`task.created`,
     `task.updated`, `task.comment.added`). The receiver uses no other.

6. **Try it.** Send the plugin's test event. Its delivery log shows 200, and `services/paca_receiver/start.sh status`
   shows the line. The test starts nothing.

## When a delivery fails

For every host that it refuses Paca gives one general message, `domain not permitted by plugin manifest`,
also when the manifest is right and the address is the reason (tried).

| What to check | How it has to be |
|---|---|
| The manifest | `allowedOutboundDomains` names the host of the webhook's URL, not `*`, and the URL is `https` |
| The address | the name leads to the receiver from inside the API container; for a private address the name is in `PLUGIN_FETCH_PRIVATE_HOSTS`, and for 100.64/10 `PLUGIN_FETCH_ALLOW_CGNAT` is `true` |
| The certificate | it names the host, and the API container trusts it. By the source this has another message, about the certificate |

A status in the delivery log comes from the receiver: 401 is another secret, 404 another path. The plugin
does not send a failed delivery again (tried); the receiver finds what it missed at its next read of the
board. This does not hold for a comment that should [start a draft](paca.md#drafts): when it was lost, the person has to
write a new one. After a 503 the receiver's log, `state/devloop-paca-receiver/log.md`, names what was lost. With
`new comments wait already` the comment was lost. With `board events wait already` alone it was not, and still starts
its draft.

## The receiver's settings

`paca_receiver` in `workplace.local.toml`:

| Setting | Default | What it is |
|---|---|---|
| `address`, `port`, `path` | 127.0.0.1, 9890, `/paca` | where it listens: the IPv4 address of one interface that Paca reaches |
| `listen_on_every_interface` | `false` | `true` allows the address 0.0.0.0 |
| `cert_file`, `key_file`, `secret_file` | none | absolute paths; the secret's file has mode 0600 |
| `max_body_bytes`, `max_age_seconds` | 1048576, 300 | a larger or an older webhook is refused |
| `read_interval_seconds` | 600 | the board is read at least this often, also without a webhook |
| `read_error_limit` | 3 | you are told after so many failed reads of the board in a row |
| `open_within_seconds` | 900 | you are told when the conductor has not opened a Story this long after it got it |
