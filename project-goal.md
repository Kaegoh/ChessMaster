# ChessMaster - Project Goal

Written: 3 November 2026, retroactively, as the goal stood at project start.
Sources: INF2003_project_description.pdf (official brief and rubric), the final report template, and the Group 38 progress report submitted 4 October 2026 under the name MasterChess. The brief and templates are held in the owner's academic repository at modules/year2/INF2003-database-systems/brief/; they are not in this repository.
Rule: this file changes only when the brief, the rubric or an agreed group decision changes the final product. Implementation status and schema decisions belong in context.md.

## What the project is about

ChessMaster is an INF2003 Database Systems group project (Group 38, five members) for a web application that searches and analyses historical chess games from the Lichess Open Database. Chess players search for games by player, opening name, ECO code, rating range, time control, result, date and termination. They view player statistics such as rating history and most-played openings, save games with personal notes, upload their own PGN games, and explore any position to see the next moves played with their white, draw and black win rates. Users do not play chess on the site.

The brief allows either the same functions on both databases or different functions per database. The group chose different functions in one application. A web frontend calls a backend through REST APIs. PostgreSQL holds structured records: users, players, games, openings and saved games. MongoDB holds move sequences and analysis. The two databases are joined through a shared game identifier.

## Final deliverable

Due Week 13, Sunday 29 November 2026, 23:30 Singapore time. Submit one .zip to the XSite group Dropbox containing:

| Item | Format and limits |
|---|---|
| Final report | PDF, maximum 10 pages, Calibri (Body) 12, excluding cover, references and appendix. Follow the provided final report template |
| Presentation slides | .pptx, informative enough on project details |
| Presentation video | .mp4, maximum 10 minutes at normal speed. Every member presents with their name on screen |
| Source code and user manual | One zip with data, source code and a user manual. The manual must let a reader set up, configure and run the application. Leave out system libraries. If it exceeds 2 GB, provide a GitHub link with access granted |
| Peer review | Online form, emailed near final submission. It weights each member's final mark |

The progress report (10 percent) was submitted on 4 October 2026 and is complete.

## How it is graded

The project is worth 50 percent of the module: 25 percent relational and 25 percent non-relational. Within the project:

| Component | Weight | Top band (80 and above), in the rubric's words |
|---|---|---|
| Project proposal | 10% | Done |
| Presentation quality (video and slides) | 25% | Clear and logical; excellent coverage and structure; methods, analysis, results and conclusions clearly stated; implications of results and analysis discussed |
| Final report quality | 25% | Clear and comprehensive; excellent description, coverage, implementation details and analysis |
| Project quality and implementation (video, slides, report and code) | 40% | Interesting, innovative, accurate and useful application; appropriate and sufficient data; significant implementation on both relational and NoSQL databases; appropriate toolkits, APIs and algorithms; excellent coding quality |

Required content:
- Relational side: an ER diagram with different relationship kinds (1-to-many, many-to-1, many-to-many) and different data types. Basic CRUD plus advanced functions. Constraints described and justified.
- NoSQL side: a stated schema and data model suited to the data. Basic functions, then advanced functions. The template says advanced functions are "not a must but vital for obtaining high scores", judged on complexity, innovation and elegance.
- The report must say whether the NoSQL design is independent of the SQL design, why, and how it was designed or converted.
- A rigorous SQL versus NoSQL comparison is required in the presentation, even though each database serves different functions.
- Discussion of scalability, reliability and security, with limitations and future improvements, followed by a reflection.
- Presentation in this order: background and dataset, relational implementation and demo, NoSQL implementation and demo with the comparison, then optional performance analysis.
- The data volume must be "sufficient for a complete and realistic demonstration".

Extra credit: innovative ideas, advanced technologies and user interfaces, and advanced SQL, NoSQL and DBMS features such as aggregates, nested queries, views, non-standard integrity constraints and data analytics. Optional speed and throughput analysis is invited.

Penalties: 20 percent per day late per deliverable. A video of 11 to under 15 minutes loses 3 percent of the overall project marks, 16 to under 20 minutes loses 5 percent, and 31 minutes or more loses 10 percent. Plagiarism scores zero on both assessments involved.

## Scope

In scope: game search with the filters above, player statistics, saved games with notes, PGN upload, the position explorer, user accounts, importing Lichess data into both databases, and a web frontend over a REST backend.

Out of scope: playing chess, puzzles, and live engine analysis beyond evaluations already in the source data.

## Definition of done

- [ ] All four items are in one .zip, submitted by 29 November 2026, 23:30.
- [ ] The report is 10 pages or fewer in Calibri 12 and follows the template sections, including team members' scopes and contributions.
- [ ] The video is 10 minutes or shorter, every member presents with their name visible, and it follows the required order.
- [ ] The ER diagram shows 1-to-many, many-to-1 and many-to-many relationships and mixed data types.
- [ ] CRUD works and is demonstrated on PostgreSQL. Advanced queries, views and constraints are shown and justified.
- [ ] MongoDB basic and advanced functions work and are demonstrated, and its data model is justified.
- [ ] The SQL versus NoSQL comparison is presented with evidence.
- [ ] Scalability, reliability, security, limitations and reflection are covered.
- [ ] A fresh machine can run the application by following the user manual.
- [ ] The imported data volume supports a realistic demonstration.

## Open questions that affect the final product

Two of the three open at the start are resolved, and the third has a draft:

- Final product name: ChessMaster, confirmed by the user on 11 November 2026. The submitted proposal used MasterChess.
- Final data volume: the 1M set, 1,000,000 games evenly sampled from the January 2025 archive, decided on 18 November 2026 for every feature and benchmark. The proposal's January to December 2025 scope was narrowed to this one month; 10,000 and 100,000-game sets are also supplied for quick setup.
- SQL versus NoSQL comparison (draft, to confirm with the group): the same move filters implemented and measured on both databases over the 1M set, plus the analytics placement (report section 3.8, Appendix D).

## Product-level changes

- 13 October 2026, group decision: saved games with notes became playlists. Each user can own several playlists, a game can appear in several playlists, and each entry has its own note.
- 13 October 2026, group decision: tournaments are imported from the source only. Creating tournaments in the app was removed.
- 13 October 2026, group decision: accounts use a username and password only, with user and superuser roles. Uploaded games are visible to everyone once ready. Only the uploader or a superuser can edit or delete them.
