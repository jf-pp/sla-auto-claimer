# Architecture Diagram

Este documento describe la arquitectura por capas de SLA Auto-Claimer y las relaciones entre sus componentes principales.

## Application Architecture

<!-- mermaid-checked: no \n, no em-dash/en-dash, no {} in labels, subgraphs are id["label"], arrows are -->|"label"|, all subgraphs closed by end, ids unique -->
```mermaid
flowchart TD
    subgraph Presentation["Presentation"]
        Web["Dashboard Web"]
        Api["API REST FastAPI"]
        Cli["CLI"]
    end
    subgraph Application["Application"]
        Claim["AutoClaimService"]
        Account["AccountService"]
        Scheduler["SchedulerService"]
    end
    subgraph Domain["Domain"]
        Ports["Ports Interfaces"]
        Entities["Entities"]
        Extractor["CodeExtractor"]
    end
    subgraph Infrastructure["Infrastructure"]
        Sqlite["SQLiteRepository"]
        Youtube["YouTubeProvider"]
        Netmarble["NetmarbleClient"]
    end
    subgraph Storage["Data Storage"]
        AppDb[("SQLite Database")]
    end
    subgraph External["External Services"]
        YtApi["YouTube RSS and yt-dlp"]
        CouponApi["Netmarble Coupon API"]
    end

    Web -->|"HTTP requests"| Api
    Cli -->|"executes commands"| Claim
    Api -->|"uses"| Claim
    Api -->|"uses"| Account
    Api -->|"configures"| Scheduler
    Scheduler -->|"triggers synchronization"| Claim
    Claim -->|"uses pure rules"| Extractor
    Claim -->|"calls abstractions"| Ports
    Account -->|"calls abstraction"| Ports
    Ports -.->|"implemented by"| Sqlite
    Ports -.->|"implemented by"| Youtube
    Ports -.->|"implemented by"| Netmarble
    Sqlite -->|"reads and writes"| AppDb
    Youtube -->|"fetches metadata"| YtApi
    Netmarble -->|"validates and redeems"| CouponApi
```

### Technology Stack Summary

| Layer | Technology | Version | Purpose |
|---|---|---|---|
| Presentation | FastAPI and Uvicorn | FastAPI >=0.110.0 / Uvicorn >=0.28.0 | Dashboard, API endpoints and local web server |
| Presentation | Python CLI | Python 3 | Command-line automation and account operations |
| Application | Python services | Project-defined | Claims, account management and scheduling |
| Domain | Python ABC and dataclasses | Python 3 | Entities, ports and pure coupon extraction rules |
| Infrastructure | SQLite | Python sqlite3 | Accounts, video cache and claim history |
| Infrastructure | Requests | >=2.31.0 | YouTube and Netmarble HTTP integrations |
| Infrastructure | yt-dlp | >=2024.4.0 | Metadata fallback for YouTube |
| Integration | Pydantic | >=2.6.0 | API request and response models |

### Data Storage & External Services

SQLite stores player accounts, processed YouTube videos and claim history. YouTube RSS provides the primary metadata source, with yt-dlp as a fallback. The Netmarble coupon API is accessed through a two-step GET and POST redemption flow.

### Key Architectural Decisions

- The application uses ports in the domain and adapters in infrastructure to invert external dependencies.
- The claim workflow implements deduplication, circuit breaking and randomized delays to reduce automated behavior.
- The scheduler and presentation layers consume application services so the CLI and web UI share the same business workflow.

## Component Relationships

<!-- mermaid-checked: no \n, no em-dash/en-dash, no {} in labels, subgraphs are id["label"], arrows are -->|"label"|, all subgraphs closed by end, ids unique -->
```mermaid
flowchart LR
    subgraph CPresentation["Presentation"]
        CWeb["Dashboard"]
        CApi["API Routes"]
        CCli["CLI"]
    end
    subgraph CApplication["Application"]
        CAccount["AccountService"]
        CClaim["AutoClaimService"]
        CScheduler["SchedulerService"]
    end
    subgraph CDomain["Domain"]
        CPorts["Domain Ports"]
        CEntities["Entities"]
        CExtractor["CodeExtractor"]
    end
    subgraph CInfrastructure["Infrastructure"]
        CRepo["SQLiteRepository"]
        CYoutube["YouTubeProvider"]
        CNet["NetmarbleClient"]
    end

    CWeb -->|"calls REST"| CApi
    CCli -->|"delegates"| CAccount
    CCli -->|"delegates"| CClaim
    CApi -->|"delegates"| CAccount
    CApi -->|"delegates"| CClaim
    CApi -->|"configures"| CScheduler
    CScheduler -->|"starts synchronization"| CClaim
    CClaim -->|"extracts codes"| CExtractor
    CClaim -->|"uses"| CPorts
    CAccount -->|"uses"| CPorts
    CClaim -->|"stores and loads"| CRepo
    CClaim -->|"fetches videos"| CYoutube
    CClaim -->|"redeems codes"| CNet
    CRepo -.->|"implements"| CPorts
    CYoutube -.->|"implements"| CPorts
    CNet -.->|"implements"| CPorts
    CEntities -.->|"shared data"| CClaim
```

### Component Inventory

| Component | Layer | Type | Responsibility |
|---|---|---|---|
| Dashboard | Presentation | Web template | Displays accounts, history, status and scheduler controls |
| API Routes | Presentation | FastAPI router | Exposes web and account management operations |
| CLI | Presentation | Command handlers | Runs synchronization and account commands |
| AccountService | Application | Use case | Validates and manages player accounts |
| AutoClaimService | Application | Use case | Orchestrates extraction, deduplication and redemption |
| SchedulerService | Application | Background service | Runs periodic synchronization with jitter |
| Domain Ports | Domain | ABC interfaces | Define repository, video and redemption contracts |
| Entities | Domain | Dataclasses | Represent accounts, videos and claim records |
| CodeExtractor | Domain | Pure parser | Extracts valid coupon codes from descriptions |
| SQLiteRepository | Infrastructure | Repository adapter | Persists accounts, cache and claim history |
| YouTubeProvider | Infrastructure | External adapter | Retrieves current video metadata |
| NetmarbleClient | Infrastructure | External adapter | Performs Netmarble validation and redemption |
