# Changelog

All notable changes to this project will be documented here.

Format based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/).

---

## [1.6] — 2026-03-15

### Added
- `-f` / `--force-delete` flag to move bulk emails directly to trash
- Per-batch statistics at the end of each processed block (bulk, protected, uncertain, normal with %)
- Top 10 bulk senders ranking per batch to facilitate manual cleanup by sender
- Separate `config.yaml` file — all personal settings kept outside the code
- Uncertainty zone: ambiguous emails receive a `bulk-email-uncertain` label (orange) instead of being marked as bulk

### Fixed
- Detection of personal email in body when separated by semicolons (`email@a.com;email@b.com`)
- HTML extraction now inserts space when closing block tags, preventing words from merging
- Unsubscribe links in email footers no longer override financial/personal content protections
- Identifiers such as email address and ID number now always protect, regardless of bulk score

---

## [1.5] — 2026-03-14

### Added
- Checkpoint system using `estado.json` — resumes from where it left off
- Reverse chronological processing using `before:` in Gmail query
- Size-based sorting within each batch (largest → smallest) to free space faster
- Base support for `-f` trash mode

---

## [1.4] — 2026-03-13

### Added
- Email body analysis for marketing signals (promotional language, unsubscribe links, HTML structure)
- Individual context detection in body (order number, protocol, ticket, contract)
- Thread detection (`In-Reply-To`, `References`) as immediate protection
- Human signature detection in body (phone number, sign-offs, etc.)
- Protection based on provider's IMPORTANT label
- Marketing language detection in body ("check out our deals", "exclusive offer", etc.)
- Support for RD Station and ActiveCampaign campaign headers

### Fixed
- "Hello John" alone no longer protects when strong bulk signals are present (superficial personalization)

---

## [1.3] — 2026-03-12

### Added
- Protection via personal identifiers in body (name, email, ID number, own newsletters)
- Protection via known transactional domains (banks, e-commerce, government, etc.)
- Sender address check to skip emails sent by the mailbox owner
- Support for multiple personal identifiers via configurable list
- Income statement, tax declaration, and fiscal document terms added to protection list

---

## [1.2] — 2026-03-11

### Added
- Weighted scoring system per signal type
- Transactional subject protection (order, invoice, tracking, 2FA, booking, etc.)
- Marketing platform detection in headers (Mailchimp, SendGrid, HubSpot, Brevo, Klaviyo, etc.)
- Detection of `Precedence: bulk/list` and `Feedback-ID` with marketing patterns
- Detection of multiple recipients and undisclosed recipients

---

## [1.1] — 2026-03-10

### Added
- OAuth 2.0 authentication with Gmail API
- Automatic label creation in Gmail with configurable color
- Simulation mode (`simulation_only: true`) to test without making changes
- Simultaneous logging to file and console
- Basic list header detection (`List-Unsubscribe`, `List-ID`)

---

## [1.0] — 2026-03-10

### Release notes
This is the initial release of the project. **Gmail support only**, via the Google Gmail API.

Portability to other providers (Yahoo Mail, Outlook, etc.) is planned for future versions. The core classification engine is provider-agnostic and can be reused.

### Added
- Initial project structure
- Gmail API connection
- Basic bulk email detection via headers
- `bulk-email` label application
