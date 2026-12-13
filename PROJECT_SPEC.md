# Duplicate File Finder

## Prosjektspesifikasjon og utviklingsplan

**Dokumentversjon:** 2.0\
**Prosjektstatus:** Planlegging\
**Primærplattform:** Zorin OS / Linux\
**Sekundærplattform:** Windows 10/11\
**Språk i brukergrensesnittet:** Norsk bokmål først, klargjort for
engelsk\
**Formål:** Finne, analysere og rapportere dupliserte filer og relaterte
filversjoner på lokale disker og nettverkslagring.

------------------------------------------------------------------------

# 1. Visjon og mål

Duplicate File Finder skal være et moderne desktop-program for å finne
og analysere:

-   Identiske filer med samme navn.
-   Identiske filer med forskjellige navn.
-   Kopier med suffikser som `(1)`, `(2)` og `- Copy`.
-   Revisjonsvarianter som `rev A`, `rev B`, `rev 1` og `rev 2`.
-   Filer med lignende navn og samme størrelse.
-   Filer som ser ut til å være ulike revisjoner av samme dokument.
-   Filer som finnes flere steder, for eksempel både lokalt og på én
    eller flere NAS-enheter.

Programmet skal skille tydelig mellom **bekreftede duplikater**,
**mulige duplikater** og **ulike revisjoner**. Lik filstørrelse eller
lignende filnavn er aldri alene bevis på at to filer er identiske.

Første versjon skal være et analyseverktøy. Ingen filer skal slettes,
flyttes, overskrives eller endres automatisk.

# 2. Overordnede prinsipper

1.  Sikkerhet og korrekthet prioriteres foran hastighet.
2.  Skanning skal som standard være skrivebeskyttet.
3.  Alle resultater skal kunne forklares: Programmet skal vise hvorfor
    filer er gruppert.
4.  Lokale mapper, monterte nettverksdisker og direkte SMB-kilder skal
    bruke samme interne filkildegrensesnitt.
5.  Nettverksbrudd og ufullstendige skanninger skal registreres tydelig.
6.  Brukeren skal ha kontroll over hvilke kilder som skannes.
7.  Programmet skal være modulært og kunne utvides uten å skrive om
    kjernen.
8.  Store filsamlinger skal håndteres uten at brukergrensesnittet
    fryser.

# 3. Plattform og foreslått teknologi

## 3.1 Teknologistakk

-   Python 3.11 eller nyere.
-   PySide6 for grafisk brukergrensesnitt.
-   SQLite for lokal database.
-   `hashlib` for SHA-256.
-   `pathlib` og `os.scandir` for lokal filsystemtilgang.
-   `smbprotocol` / `smbclient` for SMB 2.x og SMB 3.x.
-   Operativsystemets CIFS-klient for valgfri SMB1-kompatibilitet.
-   `keyring` for sikker lagring av legitimasjon der dette støttes.
-   QThread eller tilsvarende kontrollert bakgrunnsarbeid for skanning.
-   `pytest` for automatiserte tester.

Avhengigheter skal versjonslåses i prosjektets avhengighetsfil.
Biblioteker skal ikke velges kun fordi de er enkle å bruke;
protokollstøtte, vedlikehold, lisens og sikkerhet skal vurderes.

## 3.2 Plattformstrategi

Utvikling og første testing skal skje på Zorin OS. Arkitekturen skal
samtidig unngå unødvendige Linux-avhengigheter slik at Windows-støtte
kan implementeres senere.

Plattformspesifikke funksjoner skal isoleres i egne moduler. Ikke spre
OS-spesifikk kode gjennom GUI eller duplikatmotor.

# 4. Filkilder

Programmet skal støtte følgende kildetyper:

## 4.1 Lokale kilder

-   Interne harddisker og SSD-er.
-   Eksterne USB-disker.
-   Valgte mapper.
-   Valgfrie undermapper.
-   Monterte filsystemer.

## 4.2 Monterte nettverkskilder

Eksempler på Linux-stier:

-   `/mnt/nas`
-   `/media/<bruker>/nas`

Eksempler på Windows-stier:

-   `Z:\`
-   `Y:\`
-   UNC-stier som `\\NAS\Dokumenter`

Monterte nettverkskilder skal kunne legges til som vanlige skannekilder.
Programmet skal forsøke å identifisere at en kilde er nettverksbasert,
men må også fungere dersom operativsystemet ikke oppgir dette.

## 4.3 Direkte SMB/CIFS-kilder

Brukeren skal kunne registrere NAS og delte mapper uten først å montere
dem manuelt i operativsystemet.

Eksempler:

-   `//192.168.1.100/Dokumenter`
-   `//NAS/Backup`
-   `\\192.168.1.100\Dokumenter`

Programmet skal støtte:

-   Flere NAS-enheter.
-   Flere shares per NAS.
-   Flere skannekilder i samme jobb.
-   Sammenligning på tvers av alle valgte kilder.
-   Brukernavn og passord.
-   Eventuelt domene eller arbeidsgruppe der det er nødvendig.
-   Test av tilkobling og lesetilgang.
-   Valgfritt undermappevalg.

Programmet skal ikke forsøke å omgå tilgangskontroller. Brukeren må ha
gyldig lesetilgang.

# 5. SMB- og CIFS-støtte

## 5.1 Protokoller

Målet er støtte for:

-   SMB1 / CIFS -- valgfritt, for eldre NAS-utstyr.
-   SMB 2.0.2.
-   SMB 2.1.
-   SMB 3.0.
-   SMB 3.0.2.
-   SMB 3.1.1.

SMB2 og SMB3 skal foretrekkes. SMB1 skal aldri være standard.

## 5.2 Viktig implementasjonskrav for SMB1

Ikke anta at samme Python-bibliotek støtter alle SMB-versjonene.

-   Bruk en vedlikeholdt SMB-klient for SMB2/SMB3 når biblioteket
    støtter nødvendig funksjonalitet.
-   For SMB1 skal programmet bruke en separat, kontrollert
    kompatibilitetsløsning, for eksempel operativsystemets CIFS-klient
    via en eksplisitt montert ressurs.
-   SMB1 skal ikke aktiveres globalt automatisk.
-   Programmet skal ikke endre operativsystemets SMB- eller
    brannmurkonfigurasjon uten en separat, tydelig brukerhandling.
-   Hvis SMB1 ikke er tilgjengelig på operativsystemet, skal programmet
    forklare hva som mangler i stedet for å forsøke skjulte
    systemendringer.

SMB1 er en foreldet protokoll med kjente sikkerhetsrisikoer. Lokal
nettverksbruk fjerner ikke disse risikoene. SMB1 skal derfor være
valgfritt, begrenset til en konkret kilde og ledsaget av en tydelig
advarsel. Ikke eksponer SMB1 mot internett.

## 5.3 Protokollvalg i GUI

Per nettverkskilde skal brukeren kunne velge:

-   Automatisk forhandling -- anbefalt.
-   SMB1 / CIFS -- kun dersom kompatibilitetsmodulen er tilgjengelig.
-   SMB2/SMB3 med automatisk forhandling.
-   Eventuell eksplisitt SMB2/SMB3-versjon dersom klientbiblioteket
    støtter dette på en pålitelig måte.

Programmet skal vise hvilken protokoll som faktisk ble brukt når dette
kan fastslås. Det skal ikke rapportere en protokollversjon det ikke kan
verifisere.

## 5.4 Nettverksfeil

Håndter minst:

-   NAS utilgjengelig.
-   Share finnes ikke.
-   Feil brukernavn eller passord.
-   Manglende lesetilgang.
-   Tidsavbrudd.
-   Nettverksbrudd under skanning.
-   Fil utilgjengelig eller låst.
-   Endret fil under lesing.
-   Avbrutt SMB-økt.

Feil på én kilde skal ikke krasje hele programmet eller automatisk gjøre
andre kilder ugyldige.

# 6. NAS- og kildeadministrasjon

Egen visning for registrering og administrasjon av kilder.

En kilde skal kunne ha følgende innstillinger:

-   Visningsnavn, for eksempel `Hjemme-NAS`.
-   Vert eller IP-adresse.
-   Share.
-   Undermappe, valgfritt.
-   Brukernavn.
-   Domene/arbeidsgruppe, valgfritt.
-   Protokollpreferanse.
-   Krypteringskrav der klient og server støtter dette.
-   Tilkoblingstidsavbrudd.
-   Aktiv/inaktiv.
-   Notater.

Funksjoner:

-   Legg til kilde.
-   Test tilkobling.
-   Test lesetilgang.
-   Rediger kilde.
-   Deaktiver kilde.
-   Fjern kilde fra programmet.
-   Vis siste tilkoblingsstatus.
-   Vis siste vellykkede skanning.

Passord skal lagres i operativsystemets nøkkellager via `keyring` der
dette er tilgjengelig. Passord skal aldri lagres i klartekst i SQLite,
logger, eksportfiler eller vanlige konfigurasjonsfiler.

Hvis sikkert nøkkellager ikke er tilgjengelig, skal programmet be om
passord ved tilkobling eller tilby en dokumentert sikker løsning. Ikke
fall tilbake til klartekstlagring.

# 7. Skanning

Brukeren skal kunne:

1.  Velge én eller flere lokale mapper.
2.  Velge én eller flere nettverkskilder.
3.  Inkludere eller utelate undermapper.
4.  Inkludere eller utelate skjulte filer.
5.  Filtrere på filtyper.
6.  Velge direkte undermapper som skal skannes rekursivt.
7.  Ekskludere mappenavn uansett hvor de ligger og filnavnmønstre.
8.  Ekskludere valgte filendelser, blant annet vanlige bilde-, lyd-,
    video- og arkivformater.
9.  Velge skannemodus.
10. Starte, pause, fortsette og avbryte skanning.
11. Se fremdrift per kilde og samlet.
12. Se feil og advarsler underveis.

## 7.1 Skannemoduser

**Rask metadata-skanning** - Registrerer filnavn, sti, størrelse og
tilgjengelige tidsstempler. - Beregner ikke hash for alle filer. -
Brukes til å finne kandidater.

**Kandidatvisning** - Grupperer filer etter navn, normalisert navn og
størrelse for å forklare mulige treff. Kandidatgrupper begrenser ikke
innholdskontrollen.

**Full innholdskontroll** - Beregner SHA-256 for alle registrerte filer i
valgte kilder, uavhengig av filendelse. Skal vise fremdrift og gjøre
oppmerksom på forventet nettverksbelastning.

**Inkrementell skanning** - Sammenligner metadata med tidligere
skanning. - Kontrollerer bare filer som er nye eller ser ut til å være
endret. - Skal ikke gjenbruke gammel hash dersom filens identitet eller
metadata er usikker.

## 7.2 Registrerte filopplysninger

For hver fil skal programmet lagre så langt informasjonen er
tilgjengelig:

-   Kilde-ID.
-   Full sti.
-   Relativ sti innenfor kilden.
-   Originalt filnavn.
-   Filendelse.
-   Filstørrelse i bytes.
-   Endringstid.
-   Opprettelsestid der filsystemet støtter dette.
-   Filtype eller MIME-type når det er hensiktsmessig.
-   Normalisert filnavn.
-   Tolket revisjonsinformasjon.
-   Hashalgoritme og hashverdi.
-   Status for siste kontroll.
-   Eventuelle feilkoder.

Filsystemer og nettverksprotokoller kan rapportere tidsstempler
forskjellig. Tidsstempler skal derfor behandles som metadata, ikke som
bevis på filidentitet.

# 8. Normalisering av filnavn

Dette er en sentral funksjon.

Eksempler på filnavn som kan tilhøre samme kandidatfamilie:

``` text
Tegning.pdf
Tegning rev A.pdf
Tegning rev B.pdf
Tegning rev 1.pdf
Tegning rev 2.pdf
Tegning (1).pdf
Tegning (2).pdf
Tegning - Copy.pdf
Tegning_backup.pdf
```

Normaliseringen skal:

1.  Beholde originalt filnavn uendret.
2.  Lage et separat normalisert sammenligningsnavn.
3.  Beholde filendelsen som et separat felt.
4.  Håndtere store/små bokstaver etter konfigurerbar regel.
5.  Normalisere gjentatte mellomrom og vanlige skilletegn.
6.  Gjenkjenne revisjons- og kopimønstre.
7.  Være forsiktig med å fjerne ord som kan være del av det egentlige
    navnet.
8.  Registrere hvilke regler som ble brukt.

Eksempler på mønstre som kan konfigureres:

-   `rev A`, `rev B`, `rev 1`, `rev 2`
-   `revision 1`
-   `version 2`
-   `v1`, `v2`
-   `(1)`, `(2)`
-   `copy`, `copy 1`
-   `backup`, `_backup`

Reglene skal kunne aktiveres, deaktiveres og endres i innstillinger.
Programmet skal ikke bruke en aggressiv regel som fjerner alle
forekomster av `v1`, `rev` eller tall fra filnavnet.

Normaliseringsresultatet skal kunne vises til brukeren og testes mot
eksempelfilnavn.

# 9. Duplikatdeteksjon og klassifisering

Programmet skal skille mellom følgende:

## 9.1 Bekreftet duplikat

Filene har samme størrelse og identisk kryptografisk hash med samme
algoritme, beregnet fra hele filinnholdet.

SHA-256 er standard. BLAKE3 kan vurderes som et valgfritt alternativ
etter testing og dokumentasjon.

## 9.2 Sterk kandidat

Samme normaliserte filnavn og samme filstørrelse, men innholdet er ikke
kontrollert ennå.

## 9.3 Mulig duplikat

Samme eksakte filnavn, eller svært likt filnavn, men innholdet er ikke
bekreftet.

## 9.4 Svak kandidat

Samme filstørrelse, men forskjellige filnavn og ingen sterkere
sammenheng.

## 9.5 Revisjonsfamilie

Filer som ser ut til å være ulike revisjoner av samme dokument. De skal
grupperes som en familie, men ikke merkes som duplikater uten identisk
innhold. Gjenkjente revisjonsvarianter grupperes selv om filstørrelsen
er forskjellig, og vises som mulige revisjoner i kandidatlisten.

## 9.6 Språkvarianter

Filer med samme grunnnavn og språk-/regionmerker som `_Pl`, `_AGA` eller
`_De_0417` skal vises som mulige språkvarianter, også når størrelsene
er forskjellige. Dette er navnebaserte kandidater, ikke bekreftede duplikater.
De skal kunne gjennomgås i oppryddingsvisningen, men aldri forhåndsmerkes
eller velges av funksjonen for foreslåtte slettinger.

## 9.7 Poeng og forklaring

Et poengsystem kan brukes til å sortere kandidater, men poeng skal ikke
presenteres som en matematisk sannsynlighet.

Mulige signaler:

-   Eksakt filnavn.
-   Normalisert filnavn.
-   Lik filendelse.
-   Lik størrelse.
-   Revisjonsmønster.
-   Lik mappe eller beslektet filsti.
-   Identisk hash.

Hver gruppe skal vise konkrete årsaker til at filene er gruppert.

# 10. Hashing og filidentitet

-   SHA-256 skal være standard for bekreftelse av identisk innhold.
-   Hashing skal bruke streaming/chunking, ikke lese hele filen inn i
    RAM.
-   Filstørrelse kan brukes til å gruppere og forklare kandidater, men
    skal ikke begrense hvilke filer som får innholdskontroll.
-   Programmet skal kunne avbryte hashing.
-   Hashberegning skal begrenses slik at NAS og nettverk ikke
    overbelastes.
-   Hashresultater skal lagres sammen med algoritme og relevant
    filmetadata.
-   Filer som endres under hashing skal merkes som ugyldig kontroll og
    kontrolleres på nytt.

For ekstra sikkerhet kan programmet kontrollere filmetadata før og etter
hashing. Dersom størrelse eller endringstid endres under kontrollen,
skal resultatet ikke godkjennes som en gyldig hash av en stabil fil.

Identiske hasher skal fortsatt behandles med normal forsiktighet: Ved
kritiske handlinger i fremtidige versjoner bør filene kontrolleres på
nytt før flytting eller sletting.

# 11. Revisjonsanalyse

Programmet skal ha en egen analyse av revisjonsfamilier.

Eksempel:

``` text
Motor.pdf
Motor_rev_A.pdf
Motor_rev_B.pdf
Motor_rev_C.pdf
Motor_rev_1.pdf
```

Vis:

-   Mulig felles dokumentnavn.
-   Oppdaget revisjonsbetegnelse.
-   Filstørrelse.
-   Endringsdato.
-   Hashstatus.
-   Mulig revisjonsrekkefølge.

Programmet kan foreslå hvilken revisjon som ser nyest ut, men skal ikke
automatisk erklære den som korrekt eller gjeldende. Revisjonsrekkefølge
kan være alfabetisk, numerisk eller følge egne navnekonvensjoner.

Ulike revisjoner må aldri slås sammen eller slettes automatisk.

# 12. Brukergrensesnitt

GUI skal være moderne, ryddig og inspirert av Windows 11. Det skal
fungere godt på Linux og Windows.

## 12.1 Dashboard

Vis:

-   Antall registrerte filer.
-   Antall skannede kilder.
-   Antall kandidatgrupper.
-   Antall bekreftede duplikatgrupper.
-   Antall revisjonsfamilier.
-   Potensielt frigjørbar plass fra bekreftede duplikater.
-   Sist fullførte skanning.
-   Kilder med feil eller ufullstendig skanning.

Potensielt frigjørbar plass skal beregnes forsiktig. Programmet må ta
hensyn til antall kopier og størrelsen på filene, og må ikke telle
revisjonsfamilier som frigjørbar plass.

## 12.2 Kildeadministrasjon

Egen visning for:

-   Lokale mapper.
-   Monterte nettverksdisker.
-   NAS-enheter.
-   SMB-shares.
-   Tilkoblingsstatus.
-   Siste skanning.

## 12.3 Skannevindu

-   Kildevelger.
-   Valg av undermapper.
-   Skjulte filer.
-   Filtypefilter.
-   Ekskluderte mapper.
-   Skannemodus.
-   Start, pause, fortsett og stopp.
-   Fremdrift per kilde.
-   Antall filer og samlet datamengde.
-   Feil og advarsler.

## 12.4 Resultatvindu

Tabellen skal kunne vise:

-   Gruppe-ID.
-   Matchkategori.
-   Originalt filnavn.
-   Normalisert filnavn.
-   Filstørrelse.
-   Kilde.
-   NAS og share.
-   Full filsti.
-   Revisjonsbetegnelse.
-   Hashstatus.
-   Matchbegrunnelse.

Brukeren skal kunne søke, sortere, filtrere og åpne detaljvisning for en
gruppe.

## 12.5 Detaljvisning

Vis alle filer i valgt gruppe med:

-   Full filsti.
-   Kildenavn.
-   Filnavn.
-   Filstørrelse.
-   Endringsdato.
-   Revisjon.
-   Hashalgoritme og hash.
-   Kontrollstatus.
-   Hvorfor filen er gruppert med de andre.

Programmet skal tilby en trygg funksjon for å åpne filens plassering
eller åpne filen, dersom operativsystemet og brukerens tilgang tillater
det.

# 13. Scanprofiler

Brukeren skal kunne lagre gjenbrukbare skanneprofiler.

En profil kan inneholde:

-   Navn og beskrivelse.
-   Valgte lokale kilder.
-   Valgte NAS-er og shares.
-   Valgte undermapper.
-   Valgte undermapper som skannes rekursivt.
-   Mappenavn som ekskluderes uansett plassering.
-   Filendelser som utelates.
-   Filtypefilter.
-   Skannemodus.
-   Hashinnstillinger.
-   Nettverksbegrensninger.
-   Planlagt tidspunkt, dersom planlagte skanninger senere
    implementeres.

Eksempler:

-   `NAS – Dokumenter`
-   `NAS – Bilder`
-   `Lokal PC`
-   `Full NAS-kontroll`
-   `Rask ukentlig kontroll`

Profiler skal kunne kopieres, redigeres, aktiveres og deaktiveres.

# 14. Historikk og inkrementell skanning

Programmet skal lagre historikk over skanninger.

Senere skal det kunne:

-   Oppdage nye filer.
-   Oppdage filer som ser ut til å være endret.
-   Oppdage filer som ikke lenger finnes.
-   Oppdage mulige flyttinger eller omdøpinger.
-   Sammenligne skanneresultater over tid.
-   Fortsette etter avbrudd der dette er trygt.

En fil som ikke finnes i en ufullstendig skanning, skal ikke automatisk
registreres som slettet. Kilden må være fullstendig og tilgjengelig før
slike konklusjoner trekkes.

# 15. Lagringsanalyse

En senere modul skal kunne analysere:

-   Lagringsbruk per kilde.
-   Lagringsbruk per mappe.
-   Lagringsbruk per filtype.
-   Største filer.
-   Mapper med mange duplikatkandidater.
-   Bekreftede duplikater.
-   Potensielt frigjørbar plass.

Resultater skal kunne vises som tabeller og diagrammer.

# 16. Fremtidig innholdsanalyse

Arkitekturen skal åpne for egne analysemoduler, men disse er ikke krav
for første versjon.

Mulige senere funksjoner:

## 16.1 Bilder

-   Finne identiske bilder med forskjellig filnavn.
-   Finne visuelt like bilder.
-   Perceptual hash (pHash eller tilsvarende).
-   Vise bilder side om side.
-   Lese EXIF-metadata når tilgjengelig.

Visuelt like bilder skal klassifiseres som mulige treff, ikke som
identiske filer.

## 16.2 Dokumenter

-   Sammenligne tekstinnhold i tekstfiler.
-   Sammenligne PDF-dokumenter.
-   Oppdage dokumenter med likt innhold og ulik metadata.
-   Vise tekstforskjeller der formatet tillater det.

Dokumentsammenligning skal være en separat analysefunksjon og ikke
erstatte hashbasert kontroll.

## 16.3 Andre filtyper

Arkitekturen skal kunne utvides med egne analysemoduler for eksempelvis
video, lyd, arkivfiler og tekniske dokumenter.

# 17. Sikker opprydding

Sletting krever eksplisitt filvalg og bekreftelse. Bekreftede
hashduplikater kan foreslås for sletting med den nyeste filen beholdt.
Navnebaserte språkvariantkandidater skal aldri forhåndsmerkes; brukeren
må vurdere og velge dem manuelt. Lokale og SMB-filer slettes gjennom
tilknyttet filkilde, og handlinger logges.

Sletting skal aldri skje automatisk basert på filnavn, størrelse,
poengsum eller revisjonsanalyse.

Karantene på NAS må ta hensyn til at flytting mellom shares eller
filsystemer ikke alltid er atomisk. Programmet må kontrollere resultatet
før originalen eventuelt fjernes.

# 18. Database

SQLite skal brukes som lokal indeks og historikkdatabase.

Databasen bør minst ha logiske tabeller for:

-   `sources`
-   `shares`
-   `scan_profiles`
-   `scan_jobs`
-   `scan_errors`
-   `files`
-   `file_hashes`
-   `duplicate_groups`
-   `duplicate_group_members`
-   `revision_families`
-   `revision_family_members`
-   `normalization_rules`
-   `settings`
-   `schema_migrations`

Krav:

-   Databaseversjonering og migrering.
-   Transaksjoner ved oppdatering.
-   Indekser på størrelse, filnavn, normalisert navn, kilde og hash.
-   Ingen passord i klartekst.
-   Mulighet for sikkerhetskopi av database og innstillinger.
-   Databasen skal kunne gjenoppbygges ved ny skanning.
-   Brukeren kan tømme skannecache uten å fjerne kilder, profiler eller
    skannehistorikk; fysiske filer påvirkes ikke.

Databasefilen skal ikke ligge i en delt mappe på NAS som standard. Den
skal være lokal for programmet med mindre en senere, bevisst løsning for
delt database utvikles.

# 19. Ytelse og skalerbarhet

Programmet skal være konstruert for store filsamlinger, med mål om å
kunne håndtere hundretusener av filer og senere større samlinger.

Krav:

-   Ikke last alle filinnhold inn i RAM.
-   Bruk effektiv kataloggjennomgang.
-   Hash alle registrerte filer i full innholdskontroll, uavhengig av
    filendelse.
-   Bruk begrenset parallellitet mot NAS.
-   Unngå mange unødvendige samtidige SMB-forespørsler.
-   Vis fremdrift uten å blokkere GUI.
-   Støtt avbrudd og trygg gjenopptakelse.
-   Bruk databaseindekser.
-   Mellomlagre metadata forsiktig.
-   Gjenbruk hash bare når det er forsvarlig.
-   Logg skannetid, filantall, datamengde og feil.

Ytelsesmål skal testes med realistiske datasett. Programmet skal ikke
love en bestemt skannetid før dette er målt.

# 20. Arkitektur og modulstruktur

Bruk en modulær arkitektur. GUI skal ikke inneholde skannelogikk eller
direkte databaseoperasjoner.

Foreslått struktur:

``` text
duplicate-file-finder/
├── main.py
├── README.md
├── PROJECT_SPEC.md
├── requirements.txt
├── pyproject.toml
│
├── app/
│   ├── application.py
│   └── configuration.py
│
├── core/
│   ├── scanner.py
│   ├── scan_jobs.py
│   ├── duplicate_engine.py
│   ├── filename_normalizer.py
│   ├── hash_engine.py
│   ├── file_identity.py
│   ├── revision_analyzer.py
│   └── candidate_scoring.py
│
├── sources/
│   ├── base_source.py
│   ├── local_source.py
│   ├── mounted_source.py
│   ├── smb_source.py
│   ├── cifs_source.py
│   └── source_manager.py
│
├── database/
│   ├── database.py
│   ├── repositories.py
│   ├── models.py
│   └── migrations/
│
├── security/
│   ├── credentials.py
│   └── permissions.py
│
├── analysis/
│   ├── storage_analyzer.py
│   ├── image_analyzer.py
│   └── document_analyzer.py
│
├── profiles/
│   └── profile_manager.py
│
├── reports/
│   ├── csv_export.py
│   ├── json_export.py
│   └── html_export.py
│
├── gui/
│   ├── main_window.py
│   ├── dashboard.py
│   ├── scanner_view.py
│   ├── results_view.py
│   ├── source_manager.py
│   ├── nas_manager.py
│   ├── profile_manager.py
│   └── settings_view.py
│
├── resources/
│   ├── icons/
│   └── styles/
│
├── tests/
│   ├── test_normalizer.py
│   ├── test_duplicate_engine.py
│   ├── test_hash_engine.py
│   ├── test_local_source.py
│   ├── test_smb_source.py
│   └── fixtures/
│
└── data/
    └── profiles/
```

Dette er en foreslått struktur. Den kan justeres når implementeringen
viser hva som er mest hensiktsmessig, men ansvarsdelingen skal beholdes.

## 20.1 Felles filkildegrensesnitt

Alle kildetyper skal implementere et felles grensesnitt med operasjoner
tilsvarende:

-   `connect()`
-   `disconnect()`
-   `test_connection()`
-   `list_entries(path)`
-   `stat(path)`
-   `open_read(path)`
-   `get_source_info()`

Grensesnittet skal håndtere feil og metadata på en konsistent måte.
Duplikatmotoren skal ikke måtte vite om filen ligger på lokal disk,
SMB2/3 eller en SMB1-montert CIFS-ressurs.

# 21. Logging, diagnostikk og API

## 21.1 Logging

Programmet skal logge:

-   Start og slutt på skanning.
-   Kilde og skanneprofil.
-   Antall filer.
-   Nettverksfeil.
-   Tilgangsfeil.
-   Hashfeil.
-   Avbrudd.
-   Databasefeil.

Logger skal ikke inneholde passord, autentiseringstokener eller annet
sensitivt innhold.

Brukeren skal kunne eksportere en diagnostikkrapport uten hemmeligheter.

## 21.2 Fremtidig API

Arkitekturen skal gjøre det mulig å legge til et lokalt REST API senere.

Mulige bruksområder:

-   Hente skannestatus.
-   Starte en skannejobb.
-   Hente rapporter.
-   Integrere med et webgrensesnitt.
-   Varsle andre lokale tjenester.

API skal ikke implementeres i første versjon. Dersom det senere
innføres, skal det som standard bare lytte lokalt (`localhost`), kreve
autentisering ved behov og ikke eksponere filsystem eller NAS-tilgang
ukontrollert.

# 22. Eksport og rapportering

Støtt:

-   CSV.
-   JSON.
-   HTML.

Rapportene skal kunne inneholde:

-   Skannedato.
-   Kilder.
-   Skannestatus.
-   Antall filer.
-   Kandidatgrupper.
-   Bekreftede duplikater.
-   Revisjonsfamilier.
-   Filnavn og stier.
-   Filstørrelse.
-   Hashstatus.
-   Matchbegrunnelse.
-   Feil og advarsler.

Rapport skal tydelig angi om skanningen var fullført eller delvis.

# 23. Sikkerhet og personvern

-   Skanning skal være skrivebeskyttet.
-   Ingen automatisk sletting, flytting eller navneendring.
-   Ikke omgå tilgangskontroller.
-   Passord skal ikke lagres i klartekst.
-   Ikke logg legitimasjon.
-   SMB1 skal være valgfritt og tydelig advart.
-   SMB1 skal ikke aktiveres globalt automatisk.
-   Ikke endre brannmur eller systeminnstillinger automatisk.
-   Bruk dedikert NAS-konto med kun lesetilgang til skanning.
-   Symlinker skal håndteres kontrollert for å unngå uønsket rekursjon.
-   Hardlinks skal identifiseres der plattformen støtter dette.
-   Ikke følg symlinker uten en eksplisitt, dokumentert regel.
-   Feil og utilgjengelige filer skal rapporteres.
-   Eksport skal ikke inkludere passord eller hemmelige
    konfigurasjonsverdier.

# 24. Testing og akseptansekriterier

## 24.1 Testdata

Lag et kontrollert testdatasett med:

-   To filer med samme navn og identisk innhold.
-   To filer med forskjellig navn og identisk innhold.
-   Samme navn, men ulikt innhold.
-   Samme størrelse, men ulikt innhold.
-   `rev A`, `rev B`, `rev 1`, `rev 2`.
-   `(1)`, `(2)`, `Copy` og `backup`.
-   Filer med ulike filendelser.
-   Filer med mellomrom, æ, ø, å og Unicode-tegn.
-   Tomme filer.
-   Store filer.
-   Filer uten lesetilgang.
-   Symlinker og hardlinks der det er relevant.
-   Filer som endres under skanning.

## 24.2 Akseptansekriterier for første hovedversjon

Programmet skal:

1.  Skanne lokale mapper og undermapper.
2.  Skanne monterte nettverksdisker.
3.  Koble direkte til SMB2/SMB3.
4.  Ha valgfri SMB1/CIFS-kompatibilitet via separat løsning.
5.  Registrere flere NAS-er og shares.
6.  Håndtere autentisering sikkert.
7.  Finne identiske filnavn og størrelser.
8.  Normalisere revisjons- og kopibetegnelser.
9.  Gruppere kandidater uten å kalle dem bekreftede duplikater.
10. Bekrefte identisk innhold med SHA-256.
11. Sammenligne filer på tvers av kilder.
12. Vise hvorfor filer er gruppert.
13. Håndtere nettverksbrudd og delvis skanning.
14. Eksportere resultater.
15. Ikke endre eller slette filer.
16. Kjøre på Zorin OS.

Windows-støtte skal testes før den erklæres ferdig.

# 25. Utviklingsfaser

## Fase 0 -- Prosjektgrunnlag

-   Opprett prosjektstruktur.
-   Sett opp Python-miljø.
-   Sett opp PySide6.
-   Sett opp logging.
-   Sett opp testmiljø.
-   Opprett database og migreringsmekanisme.
-   Dokumenter arkitekturvalg.

## Fase 1 -- Lokal skanning

-   Mappevelger.
-   Skanning av undermapper.
-   Filmetadata.
-   Fremdrift.
-   Resultattabell.
-   Feilhåndtering.

## Fase 2 -- Filnavn og kandidater

-   Normalisering.
-   Revisjonsmønstre.
-   Kopimønstre.
-   Kandidatgrupper.
-   Forklaring av treff.

## Fase 3 -- Hashkontroll

-   SHA-256.
-   Streaming.
-   Kandidatbasert hashing.
-   Bekreftede duplikater.
-   Håndtering av filer som endres.

## Fase 4 -- SMB/CIFS

-   NAS-registrering.
-   SMB2/SMB3.
-   Test tilkobling.
-   Autentisering.
-   Skanning av shares.
-   Nettverksfeil.
-   SMB1-kompatibilitet via separat modul og eksplisitt oppsett.

## Fase 5 -- Resultater og rapporter

-   Detaljvisning.
-   Sortering og filtrering.
-   CSV/JSON/HTML.
-   Kildeoversikt.
-   Sammenligning på tvers av kilder.

## Fase 6 -- Scanprofiler og historikk

-   Lagre profiler.
-   Inkrementell skanning.
-   Historiske resultater.
-   Gjenoppta avbrutte jobber.
-   Oppdage nye og endrede filer.

## Fase 7 -- Lagringsanalyse og forbedringer

-   Lagringsoversikt.
-   Største filer.
-   Filtypefordeling.
-   Mapper med mange duplikater.
-   Ytelsesoptimalisering.

## Senere versjoner

-   Bildeanalyse.
-   Dokumentanalyse.
-   API og webgrensesnitt.
-   Planlagte skanninger.
-   Karantene og kontrollert opprydding.

# 26. Instruksjoner til AI-kodeassistent

Du skal utvikle Duplicate File Finder basert på denne spesifikasjonen.

Arbeidsregler:

1.  Les hele `PROJECT_SPEC.md` før du begynner.
2.  Følg utviklingsfasene i rekkefølge.
3.  Ikke implementer alle funksjoner i én stor operasjon.
4.  Lag en kort implementeringsplan for hver fase.
5.  Bygg modulært og hold GUI, filkilder, database og analyse adskilt.
6.  Skriv tester for hver sentrale funksjon.
7.  Kjør relevante tester etter hver endring.
8.  Oppdater README og teknisk dokumentasjon når arkitekturen endres.
9.  Ikke fjern fungerende funksjonalitet uten å forklare hvorfor.
10. Ikke legg inn passord eller hemmeligheter i kildekoden.
11. Ikke implementer sletting eller automatisk flytting i første
    versjon.
12. Ikke anta at SMB1 støttes av SMB2/3-biblioteket. Bruk separat
    kompatibilitetsløsning.
13. Ikke rapporter delvis skanning som fullført.
14. Ikke kall filer duplikater uten innholdskontroll.
15. Be om avklaring dersom et krav er tvetydig eller innebærer risiko
    for datatap.

Ved slutten av hver fase skal du levere:

-   Kort oversikt over implementerte funksjoner.
-   Endrede og nye filer.
-   Tester som er kjørt.
-   Kjente begrensninger.
-   Eventuelle avvik fra spesifikasjonen.
-   Forslag til neste fase.

**Start med Fase 0. Ikke gå videre til neste fase før prosjektgrunnlaget
er testet og fungerer.**

------------------------------------------------------------------------

# 27. Definisjon av ferdig produkt

Duplicate File Finder skal være et pålitelig, lokalt analyseverktøy som
kan indeksere og sammenligne filer på tvers av PC-er, eksterne disker og
NAS-enheter.

Det skal være tydelig forskjell på identiske filer, mulige kopier og
ulike revisjoner. Programmet skal gi brukeren god oversikt og
dokumenterbare resultater, uten å risikere originalfilene.

**Hovedprioritet: Korrekthet, sikkerhet, sporbarhet og utvidbar
arkitektur.**
