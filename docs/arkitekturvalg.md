# Arkitekturvalg

Dette dokumentet registrerer arkitekturvalg iht. PROJECT_SPEC.md kap. 26
(«Dokumenter arkitekturvalg»). Utvides fortløpende i seinere faser.

## 2026-12-13 – Fase 6-etterslep: Gjenoppta avbrutte jobber

### Checkpoint for skannejobber (kap. 19)
- `scan_jobs` fikk kolonnene `resume_token`, `dirs_seen` og
  `checkpoint_json` (migrering 2). `LocalScanWorker` lagrer jevnt
  (hver 2. sekund, og alltid ved avslutning) scannerens tilstand:
  gjenstående mappe-stack, ferdigskannede mapper, registrerte filer og
  akkumulerte tellere.
- `MetadataScanner` støtter `resume_stack`/`resume_seen_dirs`/
  `resume_seen_files` og beholder den gjenstående stacken ved avbrudd.
  En mappe markeres først som ferdigskannet når alle dens oppføringer er
  behandlet, slik at et avbrudd midt i en mappe gir full gjenopptakelse
  av den.
- `ScanJobRepository.get_interrupted` finner siste avbrutte jobb med
  checkpoint for en kilde; jobber uten checkpoint gjenopptas aldri.
  Neste skanning av samme kilde gjenoptar jobben automatisk (status
  føres tilbake til `running`), ellers startes en ny jobb.
- GUI-et informerer når en avbrutt jobb gjenopptas.

## 2026-12-13 – Fase 6: Scanprofiler og historikk

### Scanprofiler (`profiles/profile_manager.py`)
- `ScanProfile` med navn, beskrivelse og innstillinger som JSON i
  `scan_profiles.settings_json`: kilder, undermapper, ekskluderte mapper,
  filtypefilter, skannemodus, hashinnstillinger, nettverksbegrensninger og
  reservert planlagt tidspunkt (kap. 13).
- `ProfileManager` tilbyr opprettelse, redigering, kopiering, aktivering,
  deaktivering og sletting. Innstillinger valideres mot et fast skjema
  (`validate_settings`); ukjente nøkler avvises slik at profiler aldri
  inneholder data programmet ikke forstår.
- Tilknyttede kilder lagres i `profile_sources` (migrering 2).

### Historikk (`ScanHistoryRepository`, migrering 2)
- Én snapshot per skanning i `scan_history` med tilhørende filtilstand i
  `scan_history_files` (sti, størrelse, endringstidspunkt, sist kjente hash).
- Kun snapshots med `is_complete = 1` (status `completed`) kan brukes som
  sammenligningsgrunnlag (kap. 14).

### Inkrementell sammenligning (`core/incremental.py`)
- `diff_scans` klassifiserer filer som nye, endrede, fjernede eller
  flyttet/omdøpt (samme størrelse, hash og tidspunkt) mot siste
  fullstendige snapshot for kilden.
- Sikkerhetsregel: en ufullstendig skanning registrerer aldri filer som
  fjernet; sammenligningen krever fullstendig både nåværende og
  tidligere skanning.

### Skannejobb og GUI
- `LocalScanWorker` tar imot `profile_id`, linker jobben til profilen i
  `scan_job_profiles`, lagrer historikk-snapshot etter hver kjøring og
  vedlegger endringssammendraget i resultatmeldingen.
- Nye faner «Profiler» og «Historikk» i hovedvinduet: profiladministrasjon
  med kjør-knapp, og historikkvisning der et fullstendig snapshot kan
  sammenlignes med forrige (kap. 14).

## 2026-12-13 – Fase 5: Resultater og rapporter

### Rapportmodul (`reports/report.py`)
- `collect_report_data` samler kilder, filer, grupper, bekreftede
  duplikater, revisjonsfamilier og feil fra databasen.
- Eksport som CSV, JSON og HTML via felles `export_report`; alle
  formater angir skannestatus tydelig (`completed` vs. `partial`).
- Frigjørbar plass beregnes forsiktig: antall kopier minus én per
  bekreftede gruppe; revisjonsfamilier teller aldri med (kap. 12.1).
- HTML eksporterer alt med `html.escape` for å unngå injeksjon.

### GUI
- Dashboard-oppsummering: filantall, kilder, grupper, bekreftede
  duplikater, revisjonsfamilier, frigjørbar plass og sist skanning.
- Søkefelt som filtrerer resultattabellen på filnavn og sti.
- Eksportknapper for CSV/JSON/HTML med filvelger.

## 2026-12-13 – Fase 4: SMB/CIFS

### SMB2/SMB3-kilde (`sources/smb_source.py`)
- `SmbSource` bruker `smbprotocol` med automatisk protokollforhandling
  (SMB2.0.2–SMB3.1.1). Den faktiske protokollen eksponeres via
  `protocol_used` og vises kun når den er verifisert (kap. 5.3).
- SMB1 støttes aldri her: kap. 5.2 krever separat kompatibilitetsløsning
  via operativsystemets CIFS-klient, noe som ikke er en del av denne
  versjonen.
- `_SmbFileHandle` gir streamende lesing (1 MiB-chunks) over SMB for
  hashing uten å laste hele filen inn i RAM.
- Nettverksfeil mapes til `SourceError`-koder: `auth_failed`,
  `timeout`, `share_not_found`, `connect_failed`, `list_failed`,
  `not_connected` (kap. 5.4). Én feil kilde krasjer aldri programmet.

### Pålogging (`security/credentials.py`)
- `CredentialStore` lagrer passord i operativsystemets nøkkellager via
  `keyring`/`SecretStorage`. Ingen klartekst-fallback: hvis nøkkellager
  mangler, returneres `None` og brukeren spørres på nytt (kap. 6).
- Nøkkelformat: `vert/deling:brukernavn`.

### Kildehåndtering og skanning
- `SourceManager.add_smb_share` og `create_source_for_scan` gjør at
  skannejobben (`LocalScanWorker`) arbeider mot vilkårlig `BaseSource`
  – skannerjernen er uendret fra fase 1.
- GUI: «Legg til SMB …»-dialog med adresse, brukernavn og passord;
  passord lagres i nøkkellager ved vellykket input.

### Avhengigheter
- `smbprotocol==1.17.0`, `keyring==25.7.0`, `SecretStorage==3.5.0`
  lagt til i `requirements.txt` og `pyproject.toml`.

## 2026-12-13 – Fase 3: Hashkontroll

### Hashing (`core/hashing.py`)
- SHA-256 med streaming i 1 MiB-chunks; filen leses aldri inn i RAM
  (kap. 10 og 19).
- Metadata (størrelse og endringstid) sjekkes før og etter hashing;
  endring underveis gir `valid=False` med årsaken `endret_under_hashing`.
- `HashCancelled` og `threading.Event` gir trygg avbrytelse.

### Full filhashing (`core/hash_jobs.py`)
- `HashWorker` (QThread) hasher alle registrerte filer i kilden, uavhengig
  av filendelse.
- Filer med identisk gyldig hash grupperes som bekreftede duplikater
  (`duplicate_groups` med kategori `confirmed`).
- `check_status` oppdateres per fil: `ok`, `invalid` eller `error`.

### Filtilgang
- `BaseSource.open_read` implementeres for `LocalSource` i binærmodus;
  samme grensesnitt gjenbrukes av SMB-kilden i fase 4.

### GUI
- Knapp «Kontroller alle filer (SHA-256)» med bestemt fremdriftslinje
  og avbryt via «Stopp».

## 2026-12-13 – Fase 2: Filnavn og kandidater

### Normalisering (`core/normalization.py`)
- `NameNormalizer` produserer et separat normalisert sammenligningsnavn;
  originalnavn og endelse beholdes uendret som egne felt (kap. 8).
- Reglene er konservative: kun suffiksplasserte mønstre fjernes
  (`rev A`, `v2`, `(1)`, `copy`, `backup`, `kopi` …), aldri forekomster
  inne i navnet. Hvilke regler som ble brukt registreres per fil.
- Standardreglene seedes i `normalization_rules`-tabellen og kan
  aktivereres/deaktivereres via `NormalizationRuleRepository`.

### Kandidatanalysen (`core/candidates.py`)
- `analyze_candidates` grupperer filer uten innholds hashing:
  sterk kandidat (samme normalisert navn + størrelse), mulig duplikat
  (samme navn, ulik størrelse), svak kandidat (kun størrelse, begrenset
  gruppestørrelse for å unngå støy), revisjonsfamilier og språkvariantkandidater
  basert på suffikser som `_Pl` og `_De_0417`.
- Rene kopimønstre som «(1)» danner ikke revisjonsfamilier; kun ekte
  revisjonsmerker (`rev`/`version`/`v`) teller.
- Språkvariantkandidater er navnebaserte og ikke hashbekreftet; de vises
  uten forhåndsvalg for sletting i oppryddingsvisningen.
- Hver gruppe bærer konkrete forklaringer på hvorfor filene er gruppert
  (kap. 9.7). Ingen filer merkes som duplikater uten innholds kontroll
  (fase 3).

### Database
- `files.normalized_name` og `files.revision_label` fylles under
  skanning i `LocalScanWorker`.

### GUI
- Ny kandidattabell under resultattabellen viser grupper, filer og
  forklaringer etter fullført skanning.

## 2026-12-13 – Fase 1: Lokal skanning

### Skannerkjerne (`core/scanner.py`)
- `MetadataScanner` går bredddeførst via en stapel, følger aldri
  symlinker og åpner aldri filer for skriving (kap. 23).
- Pause/fortsett/stopp via `threading.Event`-basert `_Control`; avbryt
  sjekkes jevnlig underveis, og avbrutte skanninger markeres
  `CANCELLED` – aldri som fullført (kap. 26 regel 13).
- Skanneren kjenner kun til `BaseSource`-grensesnittet, slik at SMB-kilde
  i fase 4 kan plugges inn uten endringer i kjernen.

### Filkildeabstraksjon (`sources/`)
- `BaseSource` definerer felles API (`connect`, `list_entries`, `stat`,
  `disconnect`) og `SourceError` med feilkoder for feilhåndtering.
- `LocalSource` implementerer for lokale mapper; `SourceManager`
  holder styr på registrerte kilder (utvides i fase 4).

### Bakgrunnsskanning (`core/scan_jobs.py`)
- `LocalScanWorker` (QThread) kjører skanningen i en undertråd og
  emitterer fremdrift jevnlig (~4 Hz) til GUI-et, slik at grensesnittet
  aldri fryser.
- Filer lagres i batcher (500 om gangen) via `FileRepository`;
  reskanning av samme kilde erstatter gamle rader.
- Skannejobber logges i `scan_jobs`-tabellen med status
  `completed`/`cancelled`/`partial`.

### GUI (`gui/main_window.py`)
- PySide6 med ren hendelsesdriven oppsett: ingen skannelogikk i
  GUI-laget (kap. 20).
- Mappevelger via `QFileDialog`, fremdriftslinje med status og
  QTableWidget med sorteringsstøtte for resultater.

### Testmiljø
- Tester dekker skanner (funn, relative stier, skjulte filer,
  ekskluderte mapper, avbryt, pause/fortsett, lesefeil), lokal kilde
  og repositories.
- GUI-verifisering gjøres med `QT_QPA_PLATFORM=offscreen`-rykting.

## 2026-12-13 – Fase 0: Prosjektgrunnlag

### Python-miljø
- Utviklet og testet med Python 3.14.10 (spec krever 3.11+; `requires-python = ">=3.11"`).
- Virtuell miljømappe `.venv/` i prosjektroten, ikke med i kontrollert kilde.
- Avhengigheter versjonslåste i `requirements.txt` / `requirements-dev.txt`
  og `pyproject.toml` (PySide6==6.12.1, pytest==9.2.0).

### Konfigurasjon (`app/configuration.py`)
- INI-format via standardbiblioteket `configparser` – nok funksjonalitet for
  fase 0, ingen ny avhengighet.
- Dataområde følger XDG: `~/.local/share/duplicate-file-finder/` på Linux.
- Konfigurasjonen inneholder aldri hemmeligheter; passord forbeholdt
  `keyring` (implementeres i fase 4 sammen med SMB).

### Logging (`app/logging_setup.py`)
- Standard `logging` med `RotatingFileHandler` (1 MB, 3 backup) i
  `data/logs/` i tillegg til konsoll.
- Én rotlogger `duplicate_finder`; moduler bruker `get_logger(__name__)`.
- Ingen hemmeligheter logges (kap. 21.1).

### Database (`database/`)
- SQLite med WAL-journalmodus og foreign keys på.
- Migreringer definert som SQL-skript i `database/migrations/`, versjonert i
  `schema_migrations`-tabellen. Hver migrering kjøres i én transaksjon.
- Skjema versjon 1 omfatter alle logiske tabeller fra kap. 18, pluss
  `scan_job_sources` for fremdrift per kilde og per skannejobb.
- Indekser på størrelse, filnavn, normalisert navn, kilde og hashverdi.
- `rebuild_database()` støtter gjenoppbygging ved ny skanning (kap. 18).
- Databasefilen ligger alltid lokalt i programmets dataområde.

### Testmiljø
- pytest konfigurert i `pyproject.toml` (`testpaths = ["tests"]`).
- Tester dekker konfigurasjon (roundtrip, ingen hemmeligheter i fil) og
  database (migrering, idempotens, indekser, foreign keys, rollback,
  gjenoppbygging).

### Avgrensninger for Fase 0
- `keyring` er ikke installert ennå; legges til i fase 4 der legitimasjon
  trengs.
- `smbprotocol`/`smbclient` ikke installert; fase 4.
- GUI (PySide6) er installert, men første visning kommer i fase 1.