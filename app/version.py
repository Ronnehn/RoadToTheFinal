"""Version of the site. Raise VERSION and add a line at the top of CHANGES with every update."""
VERSION = "1.6.3"
DATE = "09-12-2026"
CHANGES = [
    ("1.6.3", "09-12-2026", [
        "Ophalen uit Hattrick werkt weer: een bibliotheek die de koppeling nodig heeft ontbrak op de server.",
        "Nieuw: Hattrick testen (menu → Hattrick). Haal een ronde op en vergelijk die met wat er gepubliceerd is, "
        "zonder iets op te slaan. Met een downloadbaar testresultaat.",
        "Ophalen slaat een wedstrijd over die al in de vorige (geplakte) ronde staat.",
        "Duidelijkere foutmeldingen van Hattrick, en de koppeltijd staat in Nederlandse tijd.",
    ]),
    ("1.6.2", "06-12-2026", [
        "Het CHPP-logo is nu scherp op elk scherm (vectorversie).",
    ]),
    ("1.6.1", "06-12-2026", [
        "Hattrick heeft een eigen pagina in het organisatiemenu (Hattrick), zodat je niet meer hoeft te scrollen.",
        "Het CHPP-logo staat rechtsboven op elke pagina; onderaan staat de vermelding dat de site gegevens van Hattrick.org gebruikt.",
    ]),
    ("1.6", "06-12-2026", [
        "Koppeling met Hattrick (CHPP): de organisatie koppelt één keer haar Hattrick-account bij Organisatie → Hattrick "
        "en vult per team het Hattrick-ID in.",
        "Uitslagen invoeren → Ophalen uit Hattrick: de bekeruitslagen van deze week (met verlenging en strafschoppen) "
        "worden automatisch ingevuld. Controleren en publiceren blijft handwerk; plakken en typen werkt ook nog gewoon.",
        "Nieuwe pagina's Over en Privacy (onderaan elke pagina). Contact-e-mail (onkruudwebdev@gmail.com), contactregel en \"gemaakt door\" pas je aan bij Organisatie → Instellingen.",
    ]),
    ("1.5.1", "06-12-2026", [
        "Gelijke scores delen een plek en daarna wordt doorgeteld: 40, 41, 41, 43.",
    ]),
    ("1.5", "04-12-2026", [
        "Organisatie → Rondes: elke ronde kan worden verbeterd. De opgeslagen uitslagen staan klaar in het "
        "invoerformulier; pas aan wat fout is (een uitslag, of een tegenstander met een opmerking erachter) en sla op.",
        "Verbeter je een oudere ronde, dan worden de rondes erna automatisch opnieuw berekend. Verandert de correctie "
        "wie er uitligt, dan moeten eerst de rondes erna worden verwijderd.",
    ]),
    ("1.4.2", "04-12-2026", [
        "Stand: bij een gelijke score delen spelers een plek, en de volgende speler krijgt nu het eerstvolgende nummer "
        "(1, 2, 2, 3). Voorheen werd een nummer overgeslagen (1, 2, 2, 4), waardoor bijvoorbeeld plek 43 leek te ontbreken.",
        "Uitslagen plakken: tekst achter een uitslag (\"A - B 3-1 lekker gewonnen!\", \"A 3-1 B (mooie pot)\") "
        "wordt niet meer als naam van de tegenstander opgeslagen.",
    ]),
    ("1.4.1", "19-11-2026", [
        "Uitslagen plakken: een teamnaam wordt alleen nog als hele woorden herkend (korte namen als A.I.). "
        "\"Glamour&Pain - A.I.\" werd gelezen als A.I. tegen A.I.; die wedstrijd staat nu goed.",
    ]),
    ("1.4", "19-11-2026", [
        "Nieuw tabblad Uitslagen: per ronde de wedstrijd van elk team (uitslag, wedstrijdpunten, gemiddelde voor en na), "
        "met uitleg waarom een gemiddelde omlaag kan gaan.",
        "Stand: bij een speler staat onder elk van zijn teams nu de uitslag van die ronde en wat die opleverde.",
        "Stand: uitgelegd dat het kleine getal onder een score het verschil met de vorige ronde is.",
    ]),
    ("1.3", "19-11-2026", [
        "Typfout hersteld: Robbie's heet nu Ribbie's.",
        "Organisatie → Spelers: de naam van een speler is nu direct aan te passen (naamveld + Opslaan), "
        "zonder de zes teams te raken. Dubbele namen worden geweigerd.",
    ]),
    ("1.2", "18-11-2026", [
        "Forumtabellen: is een tabel langer dan één forumbericht toestaat, dan wordt hij verdeeld over meerdere "
        "berichten (deel 1/2, 2/2 ...), elk met eigen kop en kopieerknop. Tabellen worden alleen tussen rijen geknipt.",
        "Onder elk blok staat het aantal tekens; de limiet (standaard 3.000) stel je in bovenaan Forumtabellen.",
    ]),
    ("1.1", "15-11-2026", [
        "Uitslagen plakken: regels uit Hattricks wedstrijdlijst met nummer, datum en tijd ervoor worden nu gelezen "
        "(bv. \"1 11-11-2026 17:00 Buurtteam - The Fighting Hyenas 0 - 13\"). Een gelijke stand zonder shoot-out "
        "wordt op strafschoppen gezet: vul de shoot-out nog in.",
        "Teams: kies de volgorde. Standaard verst in de beker eerst (nog in de beker, dan hoe later uitgeschakeld), "
        "daarna het gemiddelde.",
        "Gelijke scores delen een plaats en staan op alfabet (spelers en teams).",
        "Het versienummer staat onderaan elke pagina en bij /healthz.",
    ]),
    ("1.0", "13-11-2026", ["Eerste versie op Render."]),
]
