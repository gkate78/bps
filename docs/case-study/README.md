# BPS: project case study

This folder explains what BPS is for, where its data comes from, how it is built, what is in its database, why the main choices were made, and what it can't do yet. It is written for someone who has to understand the project or take it over.

**Online demo (made-up data):** https://bps.apps.vibecamp.ph · **Code:** this repository · **Feature list:** [FEATURES.md](../FEATURES.md) · **Decisions:** [DECISIONS.md](../DECISIONS.md)

These public docs describe how BPS works, not the shop's business. Prices, fees, costs, income and fixes to live data are kept in a private repo ([DEC-080](../DECISIONS.md#repository)), so the examples here use made-up numbers.

## In 30 seconds

A small print shop in the Philippines is also where its neighbours pay their bills, buy mobile load, and cash in or cash out with GCash and Maya. All of that money passes through one counter and one cash drawer. Bills used to be kept in a spreadsheet, and the shop sales in a separate register app. Nothing stopped a bill from being entered twice, nothing showed which bills still had to be paid to the biller, and closing the day meant adding up several places by hand.

BPS puts it all in one app on the shop computer. A cashier rings up one sale that can hold print services, loads, cash-ins, cash-outs and bills, and BPS saves each part to its own records with the right charges and receipts. It tracks every bill until it is paid to the biller, and End of day works out what the drawer and each e-wallet should hold. Reports and Insights then show where the income comes from. Every start of the app makes a backup and proves it can be restored.

| At a glance | |
|---|---|
| Users | The owner (admin), cashiers (encoders), a designer; customers can see their own bills |
| Stack | Python 3.14, FastAPI, SQLModel/SQLAlchemy, SQLite, Alembic, Jinja templates with plain JavaScript, Docker, GitHub Actions |
| Runs on | The shop computer (WSL, served to the other shop computers over the shop network); an online demo on Dokploy with made-up data |
| Size | About 15,000 lines of Python, 6,000 of JavaScript and 4,400 of templates; 34 tables; 12 database migrations; about 250 automated tests |
| Record keeping | Over 120 recorded decisions ([DECISIONS.md](../DECISIONS.md)) and a numbered backlog ([BACKLOG.md](../BACKLOG.md)) |
| History | Started in March 2026 in the Data Engineering Pilipinas organisation (`dataengineeringpilipinas/bps`), developed in this fork since |

## Chapters

| # | Chapter | Answers |
|---|---|---|
| 00 | [Project overview](00_PROJECT_OVERVIEW.md) | What problem, for whom, how BPS solves it, and what it changed |
| 01 | [Data sources](01_DATA_SOURCES.md) | Where every record comes from, what goes out, and the data-quality rules |
| 02 | [Architecture and pipeline](02_ARCHITECTURE_AND_PIPELINE.md) | How the parts fit, how to run and check it, where to look when it breaks |
| 03 | [Data model](03_DATA_MODEL.md) | Every table, how they connect, and the rules behind the key columns |
| 04 | [Design decisions](04_DESIGN_DECISIONS.md) | The main choices and the alternatives they beat, linked to the decision log |
| 05 | [Reports and insights](05_REPORTS_AND_INSIGHTS.md) | What each report answers, how to read it, and its caveats |
| 06 | [Limitations and next steps](06_LIMITATIONS_AND_NEXT_STEPS.md) | What BPS can't do yet, the risks, and what to build next |

## How to read this

| If you want | Read |
|---|---|
| A 5-minute overview | This page and [00 Overview](00_PROJECT_OVERVIEW.md) |
| To understand the money | [03 Data model](03_DATA_MODEL.md#how-money-moves) and [05 Reports and insights](05_REPORTS_AND_INSIGHTS.md#end-of-day) |
| To run or maintain it | [02 Architecture and pipeline](02_ARCHITECTURE_AND_PIPELINE.md), the main [README](../../README.md) and the [recovery runbook](../recovery_runbook.md) |
| Why it is built the way it is | [04 Design decisions](04_DESIGN_DECISIONS.md), then [DECISIONS.md](../DECISIONS.md) for the full log |

## Handover checklist

What someone taking over the project needs, and where to find it:

| Question | Answer | Where |
|---|---|---|
| Can it run from this repository alone? | Yes. `scripts/make_demo_data.py` builds a full demo database, so nothing from the shop is needed | [02 · Run order](02_ARCHITECTURE_AND_PIPELINE.md#run-order) |
| No credentials, real data or machine paths committed? | Yes. Databases, exports and backups are never committed ([DEC-040](../DECISIONS.md#workflow-and-foundations)); the session secret is generated on the shop computer; tests and CI use made-up data only | [01 · Privacy](01_DATA_SOURCES.md#privacy) |
| Can the owner read what BPS does in under 3 minutes? | Yes | [00 · Project overview](00_PROJECT_OVERVIEW.md) |
| Can a new analyst read the reports and the data? | Each report's question, how to read it and its caveats; every table and its key columns | [05](05_REPORTS_AND_INSIGHTS.md), [03](03_DATA_MODEL.md) |
| Can a new developer rebuild, check and recover it? | Exact commands, CI that runs them on every push, and a runbook for each kind of failure | [02](02_ARCHITECTURE_AND_PIPELINE.md), [recovery runbook](../recovery_runbook.md) |
| Are limitations and risks stated? | Data, technical, risks and next steps | [06](06_LIMITATIONS_AND_NEXT_STEPS.md) |
