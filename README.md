# Duplicate File Finder

Moderne desktop-program for å finne og analysere dupliserte filer og
revisjonsvarianter på lokale disker og nettverkslagring (NAS/SMB).

Skanning og analyse endrer ikke filer. Sletting er en separat, eksplisitt
handling: du velger filene, bekrefter slettingen, og programmet foreslår å
beholde den nyeste filen i bekreftede duplikatgrupper. Opprydding støtter
lokale filer og SMB-filer via den tilknyttede kilden.

Detaljert spesifikasjon: se [PROJECT_SPEC.md](PROJECT_SPEC.md).

## Teknologistakk

- Python 3.11+ (utviklet og testet med Python 3.14)
- PySide6 for GUI
- SQLite for lokal database
- pytest for tester

## Komme i gang

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
```

Kjør programmet:

```bash
python main.py
```

For å skanne en NAS, velg **Bla gjennom SMB …**, skriv inn adressen til
delingen, for eksempel `smb://nas.local/Media`, og koble til. Dobbeltklikk
mapper for å navigere; velg **Bruk denne mappen** når ønsket katalog vises.
Bruk **Lagre tilkobling** etter tilkobling for å finne den igjen i listen
neste gang. Brukernavn lagres med SMB-kilden, mens passord lagres bare i
systemets nøkkellager.

Før skanning kan du velge hvilke direkte undermapper som skal med; hver
valgt mappe skannes rekursivt. Feltet **Ignorer mappenavn** hopper over
mapper med de oppgitte navnene på alle nivåer. Mappevalgene kan lagres i en
skanneprofil.

Med **Ignorer filtyper …** kan du velge bort vanlige bilde-, lyd-, video-
og arkivformater, som `.jpg`, `.png` og `.mp3`. Som standard skannes alle
filtyper. Filtypevalget kan også lagres i en skanneprofil.

**Kontroller alle filer (SHA-256)** leser innholdet i hver registrerte fil,
uavhengig av filendelse. På store kilder og NAS-er kan dette ta tid og bruke
betydelig nettverksbåndbredde.

**Tøm skannecache …** fjerner programmets registrerte filer, hasher og
duplikatgrupper, men beholder kilder, profiler og skannehistorikk. Filer på
disk eller NAS påvirkes ikke.

Resultat- og kandidattabellene kan sorteres alfabetisk etter filnavn.
Gjenkjente revisjonsvarianter vises som mulige revisjoner selv når
filstørrelsene er forskjellige.

Filer med samme grunnnavn og språk-/regionmerker, som `_Pl`, `_AGA` eller
`_De_0417`, vises også som mulige språkvarianter. Disse forslagene er basert
på filnavn, ikke filinnhold. De er ikke forhåndsmerket for sletting i
oppryddingsvisningen; kontroller dem og velg manuelt hvis du vil slette.

For kun grunnlagsjekk uten GUI:

```bash
python main.py --check
```

Kjør testene:

```bash
pytest
```

## Utviklingsstatus

| Fase | Innhold | Status |
|------|---------|--------|
| 0 | Prosjektgrunnlag: struktur, miljø, logging, database og migrering | ✅ Ferdig |
| 1 | Lokal skanning: mappevelger, metadata, fremdrift, resultattabell | ✅ Ferdig |
| 2 | Filnavn og kandidater | ✅ Ferdig |
| 3 | Hashkontroll | ✅ Ferdig |
| 4 | SMB/CIFS | ✅ Ferdig (SMB2/SMB3; SMB1 via egen CIFS-modul ikke implementert) |
| 5 | Resultater og rapporter | ✅ Ferdig |
| 6 | Scanprofiler og historikk | ✅ Ferdig |
| 7 | Lagringsanalyse | ✅ Ferdig |
| 8 | Sikker opprydding: velg duplikater å slette, forslag om beholden fil | ✅ Ferdig |

## Prosjektstruktur

``` text
duplicate-file-finder/
├── main.py                  # Oppstart
├── app/                     # Applikasjonsoppsett og konfigurasjon
├── core/                    # Skanner, skannejobber, duplikatmotor (fase 2+)
├── sources/                 # Filkilder: lokal (montert/SMB i fase 4)
├── database/                # SQLite, repositories, migreringer
├── security/                # Legitimasjon og tilgang (fase 4)
├── analysis/                # Senere analysemoduler
├── profiles/                # Scanprofiler (fase 6)
├── reports/                 # Eksport CSV/JSON/HTML (fase 5)
├── gui/                     # PySide6-grensesnitt (fase 1+)
├── resources/               # Ikoner og stiler
├── tests/                   # pytest-tester
├── docs/                    # Arkitekturdokumentasjon
└── data/profiles/           # Gjenbrukbare profiler (fase 6)
```

## Sikkerhetsprinsipper

- Skanning er skrivebeskyttet; ingen automatisk sletting eller flytting.
- Sletting av duplikater krever alltid eksplisitt brukervalg med
  forhåndsvisning og bekreftelsesdialog; alle slettingshandlinger logges.
- Passord lagres aldri i klartekst – kun i operativsystemets nøkkellager.
- Logger og eksport inneholder aldri hemmeligheter.
- Databasen ligger lokalt i programmets dataområde
  (`~/.local/share/duplicate-file-finder/` på Linux).