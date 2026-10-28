<p align="center">
  <img src="build/icon.png" width="96" alt="Ontological Studio">
</p>
<h1 align="center">Ontological Studio</h1>
<p align="center">
  Build an ontology from your documents and databases, ask it questions and get answers with evidence,<br>
  run approved actions on your business systems, and turn it into apps — in one desktop app.
</p>
<p align="center">
  <a href="https://github.com/uengine-oss/ontological-studio-releases/releases/latest"><img alt="Download" src="https://img.shields.io/github/v/release/uengine-oss/ontological-studio-releases?label=download&color=18b6a0"></a>
  <a href="https://www.uengine.org/en/docs/ontological-studio/"><img alt="Tutorial" src="https://img.shields.io/badge/tutorial-chapters%200--21%20with%20videos-4c8bf5"></a>
  <a href="#license"><img alt="License" src="https://img.shields.io/badge/license-AGPL--3.0%20%2B%20additional%20terms-555"></a>
</p>
![Ontological Studio — Home](docs/readme/en-home.png)

## Download

| OS | Installer |
|---|---|
| macOS (Apple Silicon) | [Ontological-Studio-mac-arm64.dmg](https://github.com/uengine-oss/ontological-studio-releases/releases/latest/download/Ontological-Studio-mac-arm64.dmg) |
| macOS (Intel) | [Ontological-Studio-mac-x64.dmg](https://github.com/uengine-oss/ontological-studio-releases/releases/download/v0.1.1/Ontological-Studio-mac-x64.dmg) (0.1.1 — the 0.1.2 Intel build is on its way) |
| Windows 10/11 (x64) | [Ontological-Studio-Setup-win-x64.exe](https://github.com/uengine-oss/ontological-studio-releases/releases/latest/download/Ontological-Studio-Setup-win-x64.exe) |

All versions and release notes: [releases](https://github.com/uengine-oss/ontological-studio-releases/releases).

**First launch.** The installers are not signed with an Apple Developer ID or a Windows code-signing certificate.
- **macOS 15 or later:** open the app once. When macOS says it cannot verify the app, click **Done**, go to
  **System Settings › Privacy & Security** and click **Open Anyway**.
- **macOS 14 or earlier:** right-click the app and choose **Open**.
- **Windows:** in SmartScreen, click **More info › Run anyway**.

The first start prepares the database and a sample ontology in 1–2 minutes. The app follows your OS language (English or Korean);
change it in **View › Language**. Recommended: 16 GB of memory, 2 GB of free disk space.

## Learn

| | English | Korean |
|---|---|---|
| **Tutorial** — chapters 0–21, each with a video | [uengine.org/en/docs/ontological-studio](https://www.uengine.org/en/docs/ontological-studio/) | [uengine.org/docs/ontological-studio](https://www.uengine.org/docs/ontological-studio/) |
| **Video playlist** | [English playlist](https://www.youtube.com/playlist?list=PLGO5TfttbwsI) | [Korean playlist](https://www.youtube.com/playlist?list=PLe1ESnWKzd-s) |
| **Product page** | [uengine.org/en/contents/ontologystudio.html](https://www.uengine.org/en/contents/ontologystudio.html) | [uengine.org/contents/ontologystudio.html](https://www.uengine.org/contents/ontologystudio.html) |

### Watch

| | | | |
|:---:|:---:|:---:|:---:|
| [![Introduction](https://img.youtube.com/vi/MvwogpjH5M0/mqdefault.jpg)](https://youtu.be/MvwogpjH5M0)<br>Introduction | [![A tour of the app](https://img.youtube.com/vi/9nE8dN2ynJ0/mqdefault.jpg)](https://youtu.be/9nE8dN2ynJ0)<br>A tour of the app | [![Build an ontology from a document](https://img.youtube.com/vi/ckduR9oRtuE/mqdefault.jpg)](https://youtu.be/ckduR9oRtuE)<br>Build from a document | [![Ask questions, answers with evidence](https://img.youtube.com/vi/JorUm4JD2ks/mqdefault.jpg)](https://youtu.be/JorUm4JD2ks)<br>Ask, with evidence |
| [![Connect data sources](https://img.youtube.com/vi/C3uLv6vfkBI/mqdefault.jpg)](https://youtu.be/C3uLv6vfkBI)<br>Connect data sources | [![Run actions: plan, approve, execute, cancel](https://img.youtube.com/vi/ajoW9Oxf83g/mqdefault.jpg)](https://youtu.be/ajoW9Oxf83g)<br>Run actions | [![Dashboard apps](https://img.youtube.com/vi/tnZY4FX4pyc/mqdefault.jpg)](https://youtu.be/tnZY4FX4pyc)<br>Dashboard apps | [![Code apps](https://img.youtube.com/vi/gAZZTiakdAA/mqdefault.jpg)](https://youtu.be/gAZZTiakdAA)<br>Code apps |

## What it does

- **Build** — create classes and relationships from documents and data sources. Golden questions check that the
  ontology can answer what it is meant to answer.
- **Connect without copying** — PostgreSQL, MySQL/MariaDB, Oracle and SQL Server tables become virtual nodes that are
  read at query time, and one Cypher query can join them (the Windows build connects PostgreSQL only for now).
- **Ask** — answers come with the query and the rows behind them. The Ontological Portal adds a Cypher console,
  natural language to Cypher, a schema map and time travel (bitemporal queries).
- **Act** — golden commands become actions on your business systems: plan → policy check → human approval → execute
  → undo, with compensation in reverse order.
- **Apps** — describe a dashboard with @mentions, or let a coding agent write a code app. Both can carry action buttons
  that go through the same approval.
- **Agents** — uses the Claude Code or Codex CLI signed in on your computer (no API key), or an OpenAI key.

![Build Ontology](docs/readme/en-build-ontology.png)

![Data Sources — the Ontological data fabric](docs/readme/en-data-sources.png)

## What's inside

One app runs everything on your computer, on `127.0.0.1` only — no Docker, no Neo4j:

- **PostgreSQL 16** with the **Ontological DB** extension (graph + data fabric) and the Bolt gateway
- **Studio** — the ontology workbench (FastAPI backend, Vue front end, MCP server)
- **Kinetic Action** — the action executor (plan, policy, approval, saga with compensation)
- **Ontological Portal** — the graph console
- A sample ontology, **Supply Chain Operations**, with three sample business systems (purchasing ERP, logistics WMS, customer CRM)

## Build from source

```bash
npm install
npm run build:runtime   # PostgreSQL, Ontological DB, Studio and Kinetic Action into runtime/ (from sources/)
npm start               # run from source
npm run dist            # installer in dist/
```

The Windows installer is built by GitHub Actions (`.github/workflows/windows.yml`). Architecture, build steps,
measurements, tests and known limits are documented in Korean in [docs/DEVELOPMENT.ko.md](docs/DEVELOPMENT.ko.md).

## License

Ontological Studio is developed by **[uEngine Solutions](https://www.uengine.org)**.

- The source code is licensed under the **GNU AGPL v3** ([LICENSE](LICENSE)) with **additional terms under section 7**
  ([LICENSE-ADDITIONAL-TERMS.md](LICENSE-ADDITIONAL-TERMS.md)):
  - Keep the attribution — the uEngine logo, the Ontological Studio logo and "Developed by uEngine Solutions" linked to
    www.uengine.org — where the app shows it, and include it in any work that integrates the code.
  - Do not misrepresent where the software came from.
  - Use the names and logos only as the [trademark policy](TRADEMARKS.md) allows (stricter in the Republic of Korea).
- Bundled third-party components keep their own licenses: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
- White-label, OEM or use without the AGPL obligations needs a commercial license.

Contact: https://www.uengine.org/contents/contactus.html
