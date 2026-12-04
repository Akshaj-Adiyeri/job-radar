# job-radar

Personal job-search bot for Akshaj Adiyeri. Every 4 hours it checks the job boards of employers with
strong H-1B filing histories for entry-level thermal / CFD / simulation / mechanical / facilities roles
and publishes the new ones to [`data/latest.md`](data/latest.md). A morning assistant reads that file,
verifies each posting on the company site, and prepares applications.

- `radar/sponsors.py` (weekly): counts certified H-1B LCAs per employer for engineering occupations from
  the U.S. Department of Labor disclosure files -> `data/sponsors.csv`.
- `radar/discover.py` (weekly): finds public Greenhouse / Lever / Ashby / SmartRecruiters boards for the
  top sponsors -> `data/boards.yaml`; the rest go to `data/unmapped_sponsors.csv`.
- `radar/companies.yaml`: hand-added boards (Workday, Eightfold, TSMC, Rivian ...).
- `radar/scan.py` (every 4 h): fetches all boards, filters with `radar/config.yaml`, scores by
  entry-level signals + lane fit + sponsor history, writes `data/latest.md`, `data/latest.csv`,
  `data/postings.csv`, `data/board_status.md`.

Only public job-board APIs are used; no logins, no LinkedIn.
