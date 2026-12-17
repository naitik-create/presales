# Changelog

Versions follow [Semantic Versioning](https://semver.org/): MAJOR.MINOR.PATCH.
Each release is tagged in git as `vX.Y.Z`; the current version is in the `VERSION` file.

## Unreleased

### Added
- RFP Intelligence: **AI mode and No AI mode** for each RFP (flag `feature_flags.no_ai_mode`, off by default). In No AI
  mode the synopsis, key considerations, pre-bid queries, scope, compliance and BOQ are made by rules and past answers,
  with page references, and the server blocks every paid AI call for that RFP.
- RFP Intelligence: **Delete RFP** for administrators (flag `feature_flags.delete_workspaces`, off by default). Removes
  the RFP with its documents, answers and generated files after a warning; submitted RFPs are kept.
- RFP Intelligence: **Match again from past RFPs** checks the open requirements against the latest past answers (no AI).
  Approved, matched and edited answers are left alone. Open requirements also name the closest past requirement.
- RFP Intelligence: **Sizing and BOQ figures filled from the RFP text** (flag `feature_flags.boq_from_rfp`, off by
  default). Technicians, assets, monitoring nodes, log / flow volumes, patch endpoints, HA and DR are read by rules,
  each with its reference and the RFP's words; other figures are listed as notes to check. No AI.
- Submitted RFP repository: **workbooks as the team keeps them** (flag `feature_flags.compliance_workbook`, off by
  default). One upload saves each tab as its own past RFP, with the customer editable per tab. Reads sheets with
  missing, split or repeated headings, merged answer cells and reference links; answers already stored are skipped; a
  "Yes" with a note ("third party", "not in scope") is marked To be checked instead of Compliant.
- Knowledge Hub: **Bid playbook** tab. The bid team's standing facts and rules (capability gaps, OEM qualification
  facts, mandatory notes, output rules) are kept as validated JSON, and each RFP AI step reads a short summary of them
  when the flag `feature_flags.playbook_prompts` is on (off by default). Contact details are never sent to the AI.
- RFP Intelligence: **low-cost analysis focused on Motadata's scope**. "Analyse RFP" no longer sends the whole RFP to
  AI several times:
  - requirements are found by rules (spreadsheet / table rows using the specification column, and shall / must
    sentences); AI extraction is used only when rules find fewer than 5;
  - each requirement is tagged My scope / Not mine / Unsure by keywords per ObserveOps / ServiceOps module (hardware,
    cabling, commercial, eligibility and legal clauses are Not mine); unsure ones that match a past answer become mine;
  - compliance by matching past submitted answers with the local search model plus word similarity: a match takes the
    past status and answer (Yes -> Compliant), a probable match is prefilled to check, the rest are "Not found";
  - the Scope step is built from these tags without AI; only the synopsis runs AI, on the key passages (title pages,
    non-technical clauses, bid facts) instead of the full text; other steps are generated on demand;
  - Compliance list: Scope and Past answer filters (My scope by default), a summary, "Move to my scope" / "Not mine",
    and "Ask AI for selected" (with a confirmation) for the ones not found. The compliance Excel lists only rows in scope.
- Submitted RFP repository: **bulk delete**. Tick entries (or "Select the ones with 0 answers") and delete them in
  one go, after a confirmation.
- RFP Intelligence: **bid synopsis**. RFP analysis now fills 20 tender facts with references (tender no., authority, bid
  type, value, EMD, tender fee, PBG, contract and AMC period, timeline, turnover, experience, certifications, OEM/MAF
  criteria, Make in India, consortium, evaluation method, payment terms, SLA and penalties, LD) plus ranked red flags.
  The analysis report (Word/PDF) and internal workbook open with the bid synopsis.
- RFP Intelligence: **top 10 pre-bid queries in the tender's format**. Queries are ranked by impact on the bid, with
  category, clause details and suggested change; the top 10 are pre-selected. The agent finds the pre-bid query format
  the RFP prescribes (columns and submission instructions) and the new Excel / Word downloads use exactly those columns
  (standard format when the RFP has none). On the Analysis tab, tick which queries to submit, reorder and save.
  Plan for the remaining RFP gaps: `docs/GAP-PLAN.md`.
- RFP Intelligence: **Motadata scope**. A new analysis step classifies every requirement by owner (Motadata,
  Partner / SI, Customer, Shared, Not applicable) and Motadata product and module, and summarises modules in scope,
  partner items, customer prerequisites, out-of-scope items and Motadata gaps. It reads Motadata's profile (modules,
  standard exclusions, partner scope) from the Internal presales knowledge section. Shown on the Analysis tab with owner
  filters, as a Scope column on Requirements, in the internal workbook and report, and as a Scope matrix Excel download.
  Runs after compliance in full processing and corrigenda; uses the RFP analysis agent's model settings.
- RFP Intelligence: **Motadata hardware sizing**. `app/modules/rfp/sizing_engine.py` is a Python port of the BOQ
  Generator's sizing (ObserveOps slabs from the ObserveOps sizing page, ServiceOps tables, Vulnerability + Patch from
  docs.motadata.com), checked against the original JavaScript: 0 differences over 3,000 random inputs; 120 of them are
  kept as a parity test. The architecture agent now extracts named sizing inputs with RFP references (devices, log
  GB/day or EPS, flows, APM, RUM, NCM, ping, technicians, assets, endpoints, vulnerability, sites, HA, DR, retention);
  the hardware rows per site (DC active / standby / DR) come only from the engine. Inputs can be corrected on the
  Analysis tab and the sizing recomputed (`POST /api/rfp/workspaces/{id}/sizing`). New HW sizing Excel download;
  hardware table in the report.
- RFP Intelligence: **Bid parameters tab and unpriced BOQs**. One review screen with every figure the BOQs depend on
  (customer, product line, licence type, AMC years, architecture, support window, onsite days, validity, ObserveOps and
  ServiceOps licence quantities, hardware sizing inputs), pre-filled from the bid synopsis, Motadata scope and sizing
  inputs, each showing where its value came from; BOQ minimums are checked as warnings. Save keeps every version;
  Confirm locks it. Once confirmed: **Unpriced SW BOQ** comes from the BOQ Generator (172.16.12.103:5050) through its
  existing download with `force_unpriced`, so SKUs, wording and T&C stay maintained there; **Unpriced HW BOQ** is built
  from the sizing. Needs `BOQ_GENERATOR_URL`, `BOQ_GENERATOR_USERNAME`, `BOQ_GENERATOR_PASSWORD` in `backend/.env`
  (see `.env.example`). Parameters are stored as an `rfp_agent_runs` row (`bid_parameters`), so no migration.
  Now step 6 of the bid workflow; approving the step confirms the parameters.
- RFP Intelligence: **guided bid workflow** (new "Bid workflow" tab, opened by default once the RFP is analysed).
  The bid is reviewed one step at a time on the same screen: 1 Synopsis, 2 Scope matrix, 3 Key considerations,
  4 Pre-bid queries, 5 Compliance, 6 Sizing and BOQ. In each step the team can edit everything directly (facts, dates,
  red flags, matrix rows, queries, considerations), or ask the AI to change it with an instruction ("make R014-R020
  Partner / SI", "add a query on OEM turnover"); the AI changes only that step and shows a before / after list to
  accept or discard. Compliance answers can be revised the same way for up to 30 selected requirements. Approving a
  step opens its downloads (Synopsis Word, Scope matrix Excel, Key considerations Word and "Copy for email", pre-bid
  queries Excel / Word in the tender format, compliance statement, HW sizing, unpriced HW and SW BOQs); before approval
  they are refused by the API too. Steps are approved in order of dependency (key considerations and BOQ after
  synopsis and scope; pre-bid queries after synopsis). Every edit, accepted revision or restore is a new version with
  history and restore. When an approved step changes or is reopened, the approved steps built on it are reopened and
  marked "Needs review" with the reason; corrigenda and revised RFPs do the same.
- Knowledge Hub: **Docs sites** (new tab and "Add docs site"). A whole documentation site such as
  docs.motadata.com/observeops-docs/ is registered once; its pages are found from the sitemap (or by following links
  when there is none), each page is indexed as its own source so answers cite the exact page, and navigation
  furniture (table of contents, breadcrumbs, previous / next) is left out. Sitemaps that list pages under another host
  (as docs.motadata.com does) are handled. Sync again to pick up changes: only pages whose text changed are processed,
  new pages are added and pages no longer on the site are disabled; each sync's report lists new, changed, removed and
  failed pages. Approving the site approves all its pages; label older product sites "Older product". Polite fetching
  (one page at a time, configurable pause, page limit). When the server has no internet, a stand-alone script
  (download from the site, Python 3 only) saves the site to a ZIP on any laptop, and "Import ZIP" indexes it the same
  way. Sites and page settings use existing tables (no migration). Weekly automatic sync is not scheduled yet.
- Knowledge Hub: **Import past pre-bid queries**. A past tender's pre-bid query sheet (Excel, or Word with a table) is
  read into queries with the clause, suggested change and the authority's reply; the columns found are shown before
  importing. Stored in Internal presales knowledge as "Past pre-bid queries - <customer>" (awaiting approval). The
  pre-bid query agent now reuses wording from approved past queries on the same issues, and the RFP chat finds them.
- Submitted RFP repository: the compliance sheet is checked on selection (columns found, number of pairs, sample),
  Word tables are accepted, and "Save and add another" speeds up adding several past bids.
- RFP Intelligence: **Ask this RFP** chat (button in the workspace header, a side panel available on every tab).
  Answers questions about one tender from its RFP and corrigendum text, its requirements with Motadata's compliance
  answers, the team's working outputs (synopsis, scope, key considerations, pre-bid queries, bid parameters, hardware
  sizing), approved Motadata knowledge and past submitted bids, quoting figures as the RFP states them, with
  references (RFP page, requirement number, document, past bid). Says "not found" instead of guessing; never gives
  prices. Change requests ("add a pre-bid query on log retention", "make R045 partially compliant", "make it DC + DR")
  come back as proposed changes: a change to a review step is prepared as a before / after on that step and applied
  or discarded from the chat or the step; a bid parameter or sizing input change shows before / after and Apply saves
  a new, unconfirmed version. Applied changes reopen the step for approval like any other edit. The chat history is
  shared by the team on the workspace and stored as `rfp_agent_runs` rows (no migration); it uses the RFP analysis
  agent's model settings.
- RFP Intelligence: **Key considerations** agent: what the bid team must take care of (eligibility, OEM / MAF,
  commercial and payment terms, penalties and LD, Motadata gaps, partner and customer dependencies, deviations,
  timeline, documents) with RFP reference, impact, action and owner, plus an indicative bid view. Built from the
  reviewed synopsis and scope, risks, PQ/TQ gaps, weak compliance answers and Motadata's internal presales knowledge.
  Runs in full processing and corrigenda; uses the RFP analysis agent's model settings.
- RFP Intelligence: **All approved (ZIP)** replaces the one-click bid pack: one versioned ZIP with the approved steps'
  downloads only; steps not yet approved are listed in the README. History on the Export and submit tab.
- **No pricing ever leaves the platform**: besides requesting unpriced output, every file from the BOQ Generator is
  checked and refused if it holds a formula or a number in a price column (checked against the real priced and
  unpriced BOQ layouts).
- Team collaboration: `CONTRIBUTING.md` (module ownership, laptop setup, simple pull-work-push workflow on `main`,
  conflict handling, migration rules, conventions) and GitHub Actions checks after every push (backend tests on
  PostgreSQL 18 with pgvector, single migration head, frontend type check and build).
- Ubuntu 24.04 deployment: `scripts/ubuntu/install.sh` (PostgreSQL 18 + pgvector, Node.js 22, LibreOffice, Tesseract,
  systemd services for API, workers and web, Nginx on port 80 with /api routed straight to the API, firewall rules,
  nightly backup), `update.sh` (backup, pull or check out a release, reinstall, migrate, restart), `backup.sh` and
  `restore.sh` (also restores Windows laptop backups and can carry over the API-key encryption key), and
  `docs/UBUNTU-INSTALL.md`.

### Fixed
- Pre-bid queries no longer hit the AI output limit: the agent returns the 10 that matter most, with length limits.
- A failed RFP step is not retried (and paid for) again, and no longer marks the whole workspace as Failed.
- Submitted RFP repository: a long entry in the compliance column no longer fails the upload with "Internal server
  error", and a large import no longer holds up other users.
- Submitted RFP repository: a past RFP can be saved without attaching RFP and response documents ("File type (none) is
  not supported").

### Changed
- RFP Documents tab: files upload as soon as they are chosen (no separate Upload button), and when **Analyse RFP** is
  unavailable the screen says why (no file of type "RFP documents" yet, upload in progress, or a job running).
- RFP requirements (flag `requirement_rows`, off by default): capability tables that a PDF flows as "The tool
  should …" lines become one requirement per row, page headers and table sub-headings are left out, over-long text is
  split instead of dropped, and bidder instructions (offer validity, L1, Integrity Pact, NDA) go to Submission / Legal
  instead of Unsure.
- RFP workspace tabs: Documents, Bid workflow, Other analysis (architecture, risks, PQ/TQ, BOQ inputs, executive
  synopsis), Proposal, Export and submit. Requirements and Bid parameters now live in workflow steps 5 and 6. Editing
  an agent output anywhere saves a new version instead of overwriting.
- Ask Motadata redesigned as a modern assistant: full-height layout with a slim conversation list (New chat,
  recent conversations, delete on hover); a welcome screen with suggested questions; a growing composer with the
  product choice built in (Enter to send, Shift + Enter for a new line); user questions as light bubbles; answers with
  a status badge, formatted lists and bold text, numbered citation markers, limitations, and source cards that open
  the document; copy, helpful and not-helpful actions. The gap log is now "Unanswered questions", reached from the
  conversation list.

## 1.0.2 — 2026-11-19

### Added
- Agents can use models from **OpenAI**, **Google Gemini** and **Azure OpenAI** as well as Anthropic Claude. Models are
  added in Administration > AI models with a provider (and the resource endpoint for Azure), then chosen per agent.
  Calls use each provider's HTTPS API with structured JSON output, retries, usage logging and cost estimates.
  The provider's key comes from Administration > API keys; screens warn when a selected model has no key.
- Connection test for OpenAI and Gemini keys.

### Changed
- Knowledge Hub layout simplified after reviewing it on screen: underlined tabs; four summary tiles (total, approved,
  awaiting approval, failed) that also filter the list; one toolbar row (section dropdown, search, Manage sections);
  a sources table; sections managed in a side panel with on/off switches; proper empty states with action buttons
  for Sources, Approvals and Sizing rules.

### Fixed
- RFP analysis failed at the synopsis with "compiled grammar is too large": the 20 bid facts are now requested as one
  keyed list instead of 20 object properties. A synopsis failure no longer fails the whole analysis: requirements,
  scope and compliance are kept and the Synopsis step can be generated again.
- Submitted RFP repository: compliance sheets with a "Clause No." column before the specification column were read
  as 0 answers (the clause number was taken as the requirement). Number-like columns are now skipped, the most
  specific heading wins, and sheets with only a remarks column are read (status taken from "Complied..." etc.).
- Submitted RFP repository: Save is disabled while saving (repeated clicks created duplicate entries), entries with 0
  answers are flagged, and the garbled "Â·" in the entry title is fixed.
- Dropdowns and fields now respect a set width instead of always stretching to full width.
- Usage "This month" started a day early in time zones east of UTC.

### Changed (earlier in this release)
- Knowledge Hub rebuilt: header with Upload file / Add URL; Sources, Approvals (with waiting count), Sizing rules and
  Test search as sub-pages; a quiet section list; a source list with one clear status per source (Processing,
  Failed, Awaiting approval, Approved), status filters with counts, search, live progress and empty states;
  upload with drag-and-drop, URL and new-section forms in side panels; source details in a side panel (facts,
  download / new version / fetch again, approval with note, versions, history); one-click approve or reject in the
  Approvals queue; Test search shows ranked passages with match percentage.
- Usage and budget page rebuilt: date presets (this month, 30 / 90 days, all time) and module/agent/user filters in
  one row; four headline figures; a cost-per-day bar chart with hover details; a monthly budget meter with alert
  markers and status; a cost breakdown by agent, user, module or model with share bars; a slimmer recent-calls log.
  The budget is edited in a side panel (amount, alert thresholds, hard stop). The usage API now returns daily totals.
- Buttons have one distinctive brand style across the application: pill shape (fields stay square-cornered).
  Primary = Motadata accent fill with black text, turning black on hover; secondary = black outline that fills black
  on hover; ghost = light grey pill (darker on hover), so low-emphasis actions still read as buttons;
  danger = error-colour outline. Roles page: New role is primary, Duplicate secondary, Delete danger. Links and upload labels that act
  as buttons use the same styles.
- Minimalist pass across the application: 14px interface text, 32px buttons and fields, slimmer main menu and top
  bar, smaller icons, softer section menu, one heading per admin page, crisper 6px corners, smaller switches.
- Roles and permissions simplified: plain role list, compact permission rows (All / x of y / None), descriptions only
  when a group is expanded, and a save bar that appears only when there are unsaved changes.
- Administration redesigned: grouped side navigation (People and access, AI, Platform, Monitoring) with a title and
  description for each section; no tab scroll arrows.
- Settings are now forms with labelled fields, units, on/off switches, validation, and Save/Discard per section,
  replacing raw JSON editing. Allowed URL domains are managed as a list.
- Users: search, initials avatars, role chips, and role assignment with switches.
- Roles: access shown as "n of N permissions"; the role editor groups permissions by area with All/None and switches.
- Knowledge Hub sizing rules are edited with a form (input ranges and hardware values) instead of JSON.
- AI models: agents grouped by module with plain-language descriptions and summary chips, an on/off switch, a
  Configure dialog (model, effort, output limit, time limit, retries) and "set one model for all agents"; model prices
  with add/edit dialog; embedding options shown as cards.
- API keys: provider cards with connection status (Connected, Not tested, Test failed, Not configured), masked key,
  storage location and test date; other providers in a compact list.
- Roles and permissions rebuilt as a two-pane page: role list on the left (permission and user counts), selected role
  on the right with name and description, collapsible permission groups with a plain description, group checkboxes
  (all / some / none), a permission filter, a Members tab, Duplicate and Delete, and a save bar with unsaved-change
  tracking. Built-in roles cannot be renamed.
- Tables use a light header row instead of solid black.
- AI models page rebuilt: Agents / Models / Embeddings sub-pages; agents in one compact table grouped by module;
  a single "provider not connected" banner with a link to API keys instead of a warning on every agent; editing in a
  side panel; "Change model for all agents" dialog.

## 1.0.0 — 2026-11-18

First release of the Motadata Presales Intelligence Platform (Master Specification v1.3, without Module 1).

### Modules
- **RFP Intelligence**: workspaces, document upload (PDF, Word, Excel, CSV, TXT, ZIP; OCR for scanned PDFs),
  requirement extraction, technical compliance answers with sources, analysis agents (RFP analysis, architecture and
  sizing inputs, risks, PQ/TQ, BOQ, executive synopsis, pre-bid queries), approval, corrigendum and revised-RFP handling,
  placeholder-based proposal templates, Excel/Word/PDF exports, Submitted RFP repository with answer reuse.
- **Demo Intelligence**: curated use-case library with approval, customer-specific demo scripts with unverified-step
  flags, versioning, Word/PDF export, winning scripts saved as templates.
- **Ask Motadata**: cited answers from approved Knowledge Hub sources only, rule-table sizing, feedback and gap log.
- **Team Scorecard**: points ledger with manager approval, immutable records, reversals, warnings, quarterly periods
  and reports.
- **Knowledge Hub**: sections, file upload and registered URLs, approval, versions, duplicate detection,
  permission-filtered retrieval, local or external embeddings with full re-index.
- **Administration**: users, custom roles and granular permissions, AI model per agent, model prices, usage and budget,
  settings, audit log, jobs, **encrypted API keys** (Anthropic, Voyage AI, others) and **logo uploads**.
- Shared customer contexts, global search, notifications, dashboard.

### Platform
- FastAPI + PostgreSQL/pgvector backend with a PostgreSQL job queue; Next.js frontend with Motadata brand tokens.
- Windows setup, service install (NSSM), backup and restore scripts.

### Removed before release
- Spec Intelligence (Module 1) was removed at the owner's request.
