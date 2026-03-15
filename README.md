# 📬 Bulk Email Cleaner

A Python script that connects to your email account via API, detects generic/mass-sent messages, and either labels them for review or moves them to the trash — while preserving everything personal or transactional.

Built and refined iteratively based on real-world cases, with a strong focus on **zero false positives**.

> **Current version:** 1.x — **Gmail only**.  
> Contributions to support other providers (Yahoo Mail, Outlook, etc.) are welcome — see [Contributing](#-contributing).

---

## ✅ What it does

- Detects newsletters, marketing campaigns, and bulk emails
- **Preserves** receipts, invoices, 2FA codes, delivery tracking, bank statements, and any email containing your personal data
- Processes in **reverse chronological order** (newest → oldest)
- Saves a **checkpoint** between runs — resumes where it left off
- Sorts each batch by **size** (largest first) to free up space faster
- Generates **per-batch statistics** with a ranking of top bulk senders
- Two classification levels: `bulk` (yellow label) and `uncertain` (orange label)
- **Simulation mode** to test without making any changes
- **Trash mode** (`-f`) to delete directly

---

## 🛡️ How detection works

The algorithm uses a three-stage scoring system:

### Stage 1 — Immediate protections (headers)
- Email sent by the mailbox owner themselves
- Part of a thread (`In-Reply-To` / `References`)
- Personal identifier found in the subject (name, email address, ID number)
- Subject contains transactional terms (order, invoice, tracking, 2FA, booking, etc.)

### Stage 2 — Bulk signal scoring (headers)
| Signal | Points |
|---|---|
| Campaign headers (`List-Unsubscribe`, `X-MailChimp-ID`, etc.) | +4 |
| `Precedence: bulk/list` | +3 |
| `Feedback-ID` with marketing pattern | +3 |
| Marketing sender address (`newsletter@`, `promo@`, etc.) | +1~2 |
| Multiple recipients | +1~3 |
| Undisclosed recipients | +3 |

### Stage 3 — Body analysis (only if score is high)
- **Protects** if found: personal identifier, order/protocol/ticket number, financial context (invoice, postal code, address, currency value), human signature
- **Reinforces as bulk** if found: marketing language, unsubscribe link, promotional HTML structure — **but only if no personal signals are present**
- Emails marked as **Important** by the provider are always protected

---

## 📁 Project structure

```
bulk-email-cleaner/
├── gmail_label_genericos.py   # Gmail implementation (v1)
├── config.yaml                # your personal settings — do not commit!
├── config.example.yaml        # safe example to share
├── credentials.json           # OAuth credential — do not commit!
├── token.json                 # auto-generated on first run — do not commit!
├── estado.json                # checkpoint state between runs
└── bulk_scan_*.log            # execution logs
```

---

## ⚙️ Setup — Gmail

### 1. Google Cloud Console

1. Go to [console.cloud.google.com](https://console.cloud.google.com)
2. Create a new project (e.g. `bulk-email-cleaner`)
3. **APIs & Services → Library** → search for **Gmail API** → **Enable**
4. **APIs & Services → OAuth consent screen** → External → fill in app name and email
5. **Audience → Test users** → add your email address
6. **Credentials → Create Credentials → OAuth client ID** → Desktop app → download JSON
7. Rename the file to `credentials.json` and place it in the project folder

### 2. Dependencies

```bash
pip install google-auth google-auth-oauthlib google-auth-httplib2 google-api-python-client pyyaml
```

### 3. config.yaml

Copy `config.example.yaml` to `config.yaml` and fill in your personal data:

```yaml
label: "bulk-email"
simulation_only: true       # set to false when ready to apply for real
source_folder: "INBOX"
max_emails_per_batch: 200

my_email: "you@gmail.com"

personal_identifiers:
  - "Your Name"
  - "Last Name"
  - "you@gmail.com"
  - "your-id-number"

trusted_domains:
  - "amazon.com"
  - "yourbank.com"
  # add the services you use
```

---

## 🚀 Usage

**Activate virtual environment (Mac/Linux with fish shell):**
```bash
cd ~/bulk-email-cleaner
source venv/bin/activate.fish
```

**Simulation mode** — nothing is changed, just logs what would happen:
```bash
python3 gmail_label_genericos.py
```

**Label mode** — applies a yellow label for review in Gmail:
```bash
# config.yaml: simulation_only: false
python3 gmail_label_genericos.py
```

**Trash mode** — moves bulk emails directly to the trash:
```bash
python3 gmail_label_genericos.py -f
```

On the first run, a browser window will open to authenticate. After that, `token.json` is reused automatically.

To stop: `Ctrl+C` — the checkpoint is saved and the next run will resume from where it stopped.

---

## 📊 Sample output

```
📦 Batch: 200 emails — sorting by size...
   Largest: 4821.3 KB | Smallest: 2.1 KB
───────────────────────────────────────────────────────────────────────────
🗑️→TRASH    | 4821.3 KB | From: newsletter@store.com           | This week's deals
🛡️  PROTECTED|  312.4 KB | From: noreply@mybank.com             | Your bill is due...
🛡️  PROTECTED|   45.2 KB | From: condo@buildingmgmt.com         | Invoice due in 6 days
───────────────────────────────────────────────────────────────────────────
📊 CUMULATIVE STATS so far:
   Total analyzed  :  200
   🗑️  Bulk          :    126  ( 63.0%)
   ❓  Uncertain     :      0  (  0.0%)
   🛡️  Protected     :     41  ( 20.5%)
   ✅  Normal        :     33  ( 16.5%)
   💾  Space to free : ~45.2 MB
   📬 Top bulk senders:
       1.   47x  from:newsletter@spotify.com
       2.   38x  from:noreply@linkedin.com
       3.   31x  from:news@medium.com
```

---

## 🔒 Security & privacy

- All processing is **local** — no email content is sent to external servers
- Authentication via **OAuth 2.0** — your credentials are never exposed in the code
- The `token.json` grants access to your account — **never share this file**
- The `config.yaml` contains personal data — **never commit this file**

---

## 🤝 Contributing

Contributions are welcome! The main areas for expansion:

### Porting to other providers
The core classification engine (`classify_email`, `analyze_body`) is provider-agnostic — it works with standard RFC 2822 email headers and body content.

To port to a new provider (e.g. Yahoo Mail, Outlook):
1. Create a new file (e.g. `yahoo_bulk_cleaner.py`)
2. Implement authentication and API access for that provider
3. Reuse the classification functions from the Gmail script
4. Open a Pull Request

### Other contributions
- New marketing detection patterns
- New trusted transactional domains
- Support for multiple folders simultaneously
- Richer command-line interface

---

## 📄 License

MIT
