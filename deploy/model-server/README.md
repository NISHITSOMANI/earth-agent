# The model server: Oracle Cloud "Always Free" (ADR 0041)

The online app on Vercel cannot run a language model itself: a Vercel function gets at most 2 GB of
memory and no GPU. So the model runs on a small server of our own, and the app calls it over HTTPS
with a secret token.

```
browser -> Vercel (website + API) -- HTTPS + token --> Oracle server: Caddy -> Ollama -> qwen3.5:2b
```

- **Cost:** nothing. Oracle's Always Free tier covers one Ampere A1 machine. As of 2026 the free size
  is reported as 2 cores and 12 GB of memory.
- **Speed:** slower than a laptop. Expect roughly 1–3 minutes for an AI-written report; that is an
  estimate to be measured with `check.sh`. The app allows up to 300 seconds per request.
- **If the server is down, slow or over its limits:** the app shows the plain computed answer. The
  model only words things; every number comes from the app (ADR 0010).
- **Privacy:** questions go only to your own server.

## What you do once (about 30 minutes)

### 1. Create the Oracle Cloud account

- Sign up at <https://www.oracle.com/cloud/free/>.
- Oracle asks for a card **to verify your identity only**. Always Free resources are not charged.
- Pick a **home region** near India: Mumbai (`ap-mumbai-1`) or Hyderabad (`ap-hyderabad-1`). The home
  region cannot be changed later, and Always Free machines can only be created there.

Sign-ups are sometimes rejected; trying again later or from a different network usually helps.

### 2. Create the server

Compute → Instances → **Create instance**:

| Setting | Value |
|---|---|
| Image | **Canonical Ubuntu 24.04** (the aarch64 build is chosen automatically for Ampere) |
| Shape | **Ampere → VM.Standard.A1.Flex**, **2 OCPUs, 12 GB memory** (the free limit) |
| Networking | Create a new VCN with a public subnet; **assign a public IPv4 address** |
| SSH keys | Upload your public key, or download the generated private key and keep it safe |
| Boot volume | The default is fine (free up to 200 GB in total) |

If you get **"Out of capacity"**, try another availability domain or try again later. Free Ampere
capacity comes and goes.

Note the **public IP address**, e.g. `203.0.113.7`.

### 3. Open ports 80 and 443

Networking → Virtual Cloud Networks → your VCN → Security Lists → Default Security List → **Add
Ingress Rules**:

| Source CIDR | Protocol | Destination port |
|---|---|---|
| `0.0.0.0/0` | TCP | `80` |
| `0.0.0.0/0` | TCP | `443` |

Port 80 is only used to obtain the HTTPS certificate; every model request goes over 443.

### 4. Run the setup script on the server

Your hostname is your IP with dashes instead of dots, followed by `.sslip.io`:
`203.0.113.7` → `203-0-113-7.sslip.io`. It needs no account; it just resolves to your IP so the
server can get a real HTTPS certificate.

From the project folder on your laptop:

```bash
scp deploy/model-server/setup.sh ubuntu@203.0.113.7:
ssh ubuntu@203.0.113.7
sudo MODEL_HOST=203-0-113-7.sslip.io bash setup.sh
```

It installs Ollama (reachable only from the server itself), downloads the model, creates a random
token, installs Caddy (HTTPS, a token check, and only the two endpoints the app uses), and opens
ports 80 and 443 in the instance firewall. It takes a few minutes. Print the token with:

```bash
sudo cat /etc/earth-agent-model/token
```

### 5. Check it from your laptop

```bash
MODEL_HOST=203-0-113-7.sslip.io MODEL_TOKEN=<token> bash deploy/model-server/check.sh
```

All lines should say `ok`: no token is refused, a wrong token is refused, model management is not
exposed, and the model answers. Note how many seconds the answer took.

### 6. Point the app at it

Add these to Vercel (project → Settings → Environment Variables, for Preview and Production), and to
your local `.env` if you want your laptop to use the server too:

```
EARTH_AGENT_OLLAMA_BASE_URL=https://203-0-113-7.sslip.io
EARTH_AGENT_OLLAMA_API_KEY=<token>
EARTH_AGENT_REWRITE_MODEL=qwen3.5:2b-q4_K_M
EARTH_AGENT_REPORT_MODEL=qwen3.5:2b-q4_K_M
```

Mark the token as **Sensitive** in Vercel. The app sends it only to `https://` addresses (or to
`localhost`) and refuses otherwise.

## Things to know

- **Idle reclamation.** Oracle may stop Always Free machines it considers idle: very low CPU, network
  and memory use over 7 days. The model kept in memory helps, but a quiet week could still trigger it.
  A stopped machine is not deleted; start it again in the console and the app picks it up. Upgrading
  the account to Pay As You Go exempts it from this; Always Free resources stay free, but the card is
  then billable for anything outside them.
- **Updates.** Ubuntu installs security updates automatically. To update Ollama or change the model,
  re-run `setup.sh`, for example with `MODEL=... sudo -E bash setup.sh`. It keeps the same token.
- **Rotating the token.** `sudo rm /etc/earth-agent-model/token`, re-run `setup.sh`, then update
  `EARTH_AGENT_OLLAMA_API_KEY` in Vercel.
- **Logs.** `/var/log/caddy/model-access.log` on the server, one JSON line per request.
