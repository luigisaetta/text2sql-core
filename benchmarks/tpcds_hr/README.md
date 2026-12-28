# Synthetic HR tables in TPC-DS

The TPC-DS schema with business names (see
[tpcds_business_names](../tpcds_business_names/README.md)) has 24 tables of one domain,
retail sales. Real schemas are larger and mix domains, with tables whose names and columns
look alike. To get closer to them, this folder adds **14 synthetic HR tables** to the same
schema `TPCDS` (24 → 38 tables), linked to the TPC-DS shops, depots, contact centers and
calendar, and a test battery on them.

The data is **invented** and generated with a fixed seed: no real organization, person or
salary. The table and column names avoid those of the Oracle HR sample schema (`EMPLOYEES`,
`JOBS`, `DEPARTMENTS`, ...), which the models know by heart.

| Table | Rows | Content |
|---|---:|---|
| `ORG_UNITS` | 44 | The organization tree: head office, 9 divisions, 22 departments, 14 site teams (one per shop, depot and contact center) |
| `PAY_GRADES` | 12 | Grades with the minimum and maximum annual salary and the bonus target |
| `JOB_ROLES` | 34 | Roles with their job family, grade, managerial and hourly flags |
| `STAFF_MEMBERS` | 3,331 | Everyone employed in 1998-2002: hire and termination, contract, FTE, line manager |
| `STAFF_ASSIGNMENTS` | 3,465 | History of unit, role and work site (`VALID_FROM` / `VALID_TO`): hires, promotions, restructuring |
| `SALARY_CHANGES` | 10,816 | History of the annual base salary: hire, April reviews, promotions, a market adjustment |
| `MONTHLY_PAYROLL` | 83,049 | One row per person and month: base, overtime, bonus (March), tax, benefits, net; `PAY_DATE_KEY` → `CALENDAR` |
| `ABSENCE_TYPES` | 8 | Annual leave, sickness, long-term sickness, parental, ... |
| `ABSENCES` | 33,996 | Absences with working days, status and approver |
| `PERFORMANCE_REVIEWS` | 6,054 | Yearly rating 1-5, potential, reviewer |
| `TRAINING_COURSES` | 32 | Courses with category, hours, cost per participant, mandatory flag |
| `COURSE_ENROLLMENTS` | 28,687 | Enrollments with outcome and score; `START_DATE_KEY` → `CALENDAR` |
| `OPEN_POSITIONS` | 2,192 | Vacancies of a role in a unit and site: filled, cancelled or open |
| `CANDIDATE_APPLICATIONS` | 24,822 | Applications with source channel, stage reached and outcome |

## What makes the schema harder

- **Look-alike names**: costs (`CAMPAIGNS`, `TRAINING_COURSES`), managers (`SHOPS.MANAGER`
  and `LINE_MANAGER_KEY`), employees (`SHOPS.NUMBER_EMPLOYEES` and the staff in
  `STAFF_ASSIGNMENTS`), addresses and sites.
- **Two ways of storing dates**: keys to `CALENDAR` (`PAY_DATE_KEY`, `START_DATE_KEY`) as in
  TPC-DS, and `DATE` columns (hires, assignments, absences).
- **History**: the current assignment, or the one valid on a date; the previous salary.
- **A tree** (`ORG_UNITS`), a **self reference** (`STAFF_MEMBERS.LINE_MANAGER_KEY`) and
  **questions across the two domains** (store sales per staff member of a shop).

## How the data is generated

[simulation.py](simulation.py) simulates the company month by month, from 1998 to 2002,
the years of the TPC-DS sales:
- every slot (a role in a unit, at a site for the site teams) is filled on 1998-01-01;
- people leave (resignation, dismissal, retirement, end of contract): each vacancy is an
  open position, filled later by an internal promotion from the feeder roles or by an
  external hire;
- the shops hire seasonal staff from November to January; the online units grow every
  January; the Catalog Order Processing department closes on 2001-06-30 and its clerks move
  to the contact centers;
- the reviews of a year set the April raises and the March bonuses of the next year.

[generate.py](generate.py) derives the payroll, the absences, the training enrollments and
the applications from the employment periods. The fixed data (units, grades, roles, courses,
names) is in [reference.py](reference.py). The staff work at the shop versions with sales
(`SHOP_KEY` 1, 2, 4, 7, 8, 10) and at one version of each contact center (1, 2, 4).

## Load

Connects as `TPCDS`, the owner of the tables (same connection as the renames: the password
of `T2S_DATA_DB_PASSWORD` and the DSN and wallet of the data DB in `.env`). From the
repository root:

```bash
PYTHONPATH=benchmarks uv run python -m tpcds_hr.load_hr --plan
PYTHONPATH=benchmarks uv run python -m tpcds_hr.load_hr
```

`--plan` only prints the rows per table, without the database. The load creates the tables
([hr_tables.sql](hr_tables.sql)), inserts the rows, adds and **validates** the foreign keys
([hr_foreign_keys.sql](hr_foreign_keys.sql)), gathers the statistics and grants `READ` to
the data DB user of `.env` (`T2S_DATA_DB_USER`). It is refused if an HR table already exists.
Back to the TPC-DS tables only:

```bash
PYTHONPATH=benchmarks uv run python -m tpcds_hr.load_hr --drop
```

The tables need the business names of TPC-DS (`SHOPS`, `DEPOTS`, `CONTACT_CENTERS`,
`CALENDAR`): run the renames first.

## Index and test

After the load, reindex the schema with the hints, which now include four HR tables
(`STAFF_ASSIGNMENTS`, `MONTHLY_PAYROLL`, `ORG_UNITS`, `STAFF_MEMBERS`):

```bash
uv run t2sql index --hints examples/hints_tpcds_biz.json
```

With `[index] column_values = true` in `config.toml` the index also lists the values of the
code columns (`ABSENCES.STATUS`, `SALARY_CHANGES.CHANGE_REASON`, ...): with it the battery
passes 30/30, without it 26/30, the 4 failures being values written in upper case
([eval-tpcds-hr.md](../../docs/eval-tpcds-hr.md)).

Then run the HR battery (30 cases, in English and in Italian) and, to measure the effect
of the 14 new tables on the sales questions, the existing business battery again:

```bash
uv run t2sql eval examples/sql_cases_tpcds_hr_ita.json --report
uv run t2sql eval examples/sql_cases_tpcds_biz_ita.json --report
```

Tests (no database): `uv run pytest tests/test_tpcds_hr.py`. They check that the rows match
the DDL (columns, `NOT NULL`, lengths), that every foreign key can be validated, that the
history and the payroll follow the employment, and that the same seed gives the same rows.
