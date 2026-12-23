# Changelog

All notable changes to Middagsro. Versions follow `custom_components/middagsro/manifest.json`.

## [3.3.0] - 2026-12-23

Den stabile udgave af 3.3 – alt fra 3.3.0b1–b5 samlet:

- **Madplaner fra rigtige opskrifter** (jeres samling, REMA's opskrifter, jeres madsider og Mealie), regler som Middagsro selv tjekker, sikre varer og allergier, gæster pr. dag og helligdage. Se 3.3.0b1 og b2 nedenfor.
- **REMA 1000-login bag robottjekket:**
  - Opsætningen, nyt login og "Konfigurer igen" bruger nu også login-hjælperen. Indtil nu fejlede de med "Kunne ikke få forbindelse", når REMA bad om robottjekket.
  - Sessionen holder: Middagsro logger ikke længere ind igen cirka hver anden time.
  - Digitale kvitteringer virker igen.
  - Én travl fornyelse giver ikke et nyt login.
- **Login-hjælperen på Home Assistant Container** som Docker-container (`ghcr.io/dinnsen/middagsro-login`), og Reparationer, der siger, hvordan hjælperen installeres, startes og opdateres.
- **Middagsro login 1.2.0** kræves. På Home Assistant OS tilbydes opdateringen af appen; Reparationer siger til, hvis den mangler.

## [3.3.0b5] - 2026-12-23

- **Færre logins ved genstart.** Svarer REMA travlt (eller med et enkelt HTTP 500), når den gemte session fornyes, prøves den én gang til, før Middagsro logger helt ind igen gennem robottjekket.
- **Kvitteringslogin holder bedre.** REMA-appens refresh-token findes også, når det ligger et niveau nede i svaret, så appens login kan fornyes i stedet for at logge ind igen.

## [3.3.0b4] - 2026-12-23

### REMA 1000-login: færre logins og kvitteringer igen
- **Ikke længere nyt login hver anden time.** Efter et login gennem login-hjælperen blev REMAs fornyede adgang gemt ved siden af den gamle, og den gamle blev ved med at blive sendt. Den næste fornyelse blev afvist, og Middagsro loggede ind igen gennem hjælperen og REMAs robottjek cirka hver anden time. Nu erstatter den fornyede den gamle, så sessionen holder.
- **Digitale kvitteringer virker igen bag REMAs robottjek.** Kvitteringslogin (Scan Selv) blev stoppet af det samme robottjek og fejlede uden at sige det. Nu logger login-hjælperen også ind i REMA-appen, når det sker, og Middagsro gemmer appens login, så en genstart ikke kræver et nyt. Det gælder også ekstra kvitteringslogins.
- **Middagsro login 1.2.0** kan logge ind i REMA-appen. Ældre versioner får en besked under Reparationer om at opdatere.

## [3.3.0b3] - 2026-12-20

### REMA 1000-login på Home Assistant Container
- **Login-hjælperen kører nu også uden apps.** På Home Assistant Container er »Middagsro login« en Docker-container for sig selv (`ghcr.io/dinnsen/middagsro-login`). Middagsro finder den selv på samme maskine eller på samme Docker-netværk; kører den et andet sted, kan dens adresse skrives i REMA-loginet. README'en viser, hvordan den startes.
- **Opsætning virker, når REMA beder om browsertjekket.** Første login (og nyt login og ny adgangskode) bruger nu også hjælperen, og den session, den får, bliver gemt, så Middagsro ikke skal logge ind en gang til bagefter. Uden hjælper står der, at REMA bad om et browsertjek, i stedet for "Kunne ikke få forbindelse".
- **Reparationer siger, hvad der skal gøres**, både på Home Assistant OS og Container: hvordan hjælperen installeres eller startes, og hvornår den skal opdateres.
- **Middagsro login 1.1.0:** siger sin version, og Chromium bruger ikke længere Dockers lille /dev/shm.

## [3.3.0b2] - 2026-12-19

### Rettet
- **Allergien siges én gang:** "Passer ikke til jer: har æg i", ikke "har æg (æg) i". Det, der ellers har det i, står stadig i parentes ("har æg (mayonnaise) i").
- **Madplanens overskrift følger den uge, I har valgt.** Med to uger viste overskriften altid den nyeste uge, også når I så på den første.
- **En vare uden billede** viser en tegning af sin slags (kød, mejeri, kolonial …) i stedet for et "?".

### Dokumentation
- README med nye billeder, overblik, indholdsfortegnelse og hvordan 3.3 er testet – på dansk og engelsk.

## [3.3.0b1] - 2026-12-19

### Madplanen
- **AI'en vælger blandt rigtige opskrifter.** Den får de opskrifter, der passer til ugen – jeres samling, REMA's opskrifter, jeres madsider og Mealie – og vælger blandt dem. Den finder ikke længere selv på retter, mængder eller varer: indkøbslisten bliver regnet ud fra opskrifterne.
- **Madplanen virker uden AI.** Er der ingen AI, eller svarer den ikke, for sent eller forkert, bliver planen lavet efter jeres egne regler og får "Lavet uden AI".
- **En ret, AI'en selv skriver,** kommer kun med, når I har bedt om den (et ønske, en fast dag, en favorit uden opskrift), eller når der er for få opskrifter. Den er mærket "AI-opskrift" og venter på jeres ja.
- **Reglerne bliver tjekket af Middagsro, ikke af AI'en:** ingen ret fra de sidste uger, intet I ikke kan lide eller tåle, vegetarretter, faste dage, tid på hverdage og budget. En plan over budget bliver gjort billigere. Punkter under *Det skal AI'en huske* bliver også tjekket, når de kan læses.
- **Ønsker bliver læst og holdt:** "fisk tirsdag", "fredag er vi ikke hjemme", "rester torsdag", "ingen rester", "brug fløden", "pasta højst én gang", "lav ekstra mandag", "tacofredag" og "6 gæster lørdag". Hvert ønske står på planen med ✓ eller ✗. Det, der ikke kan læses, bliver givet videre til AI'en og nævnt på planen.
- **Mere variation:** ikke det samme tilbehør tre dage i træk (naan og ris tæller begge), fisk i ugen, når en ret passer, og samme kød højst to gange. Over 70 minutter på en hverdag kun, når I selv har bedt om retten den dag.
- **Juleaften, juledag og nytårsaften er tomme fra start**, og en fast rugbrøds- eller restedag flytter ikke ind på en helligdag. Tryk på dagen, og jeres egen steg eller torsk bliver foreslået først – eller I får en idé.
- **Gæster pr. dag:** "Spiser − 4 +" på retten, eller gæster i ønskerne. Mængderne følger med, og en dag med gæster bliver aldrig en restedag.
- **Skift ret** viser tre rigtige opskrifter med tid, prisforskel ("+45 kr.") og tilbud – også uden AI – og desuden *Kun vegetar*, *Vælg i opskrifter* og *Skriv selv*. Efter skiftet står planens rigtige pris.
- **Opdater madplan** beholder jeres retter, også det, I ændrede, mens den blev lavet.

### Opskrifter og madsider
- **Madsiderne bliver brugt i madplanen.** De sider, I har valgt, bliver søgt efter ugens tilbud, årstiden, jeres kost og de retter, I har nævnt. Højst seks nye sider pr. plan, to ad gangen, og sidens robots.txt bliver fulgt.
- **En opskrift fra en madside bliver gemt med link** til siden og de varer, der passer. Næste gang bliver den brugt uden at læse siden igen, og vælger I en anden vare, husker opskriften det – med *Fortryd*.
- **Første madplan i Lidl, Netto og andre butikker uden egne opskrifter:** madsiderne er hele kilden, så de bliver brugt, uanset kontakten, og der bliver læst flere sider. Uden AI er siderne valgt fra start. Er der for få opskrifter, står det én gang med siderne nævnt og *Find flere opskrifter*.
- **En langsom eller ond side kan ikke stoppe Home Assistant:** den bliver læst i baggrunden med en tidsgrænse, og kun adresser på internettet bliver åbnet, aldrig noget i jeres eget netværk.
- REMA's opskrifter får en tid ("cirka"), og indstillingerne viser, når en side ikke kan læses.

### Varer og mængder
- **Sikker betyder sikker.** En vare bliver kun valgt uden spørgsmål, når navn og vare passer begge veje: fedtprocent, økologi, frisk, frost eller dåse, "fri for" og hel eller udskåret. Ellers bliver I spurgt.
- **Tilbud skifter kun til samme slags:** samme udskæring, fedt og type. Spegepølse er ikke pølser, og skrabeæg er ikke frilandsæg.
- **Jeres valg gælder det præcise navn.** Et gammelt valg for en hel slags varer bliver foreslået og spurgt om én gang.
- **Færre spørgsmål:** et antal, ingen behøver at tælle ("3 cm ingefær", "1 tærtedej"), er ikke et spørgsmål. De fleste uger med kendte opskrifter har højst to.
- **"Ikke fundet hos REMA":** en vare, butikken ikke har, kommer på listen med sine egne ord og den note. Det er ikke et spørgsmål, og den stopper ikke sendingen.
- **Mængderne kommer fra opskrifterne**, regnet om til jeres husstand. Rester er til 1 aften plus dem, der spiser resten. Kartofler, ris og pasta uden mængde er en portion pr. person.
- **Hele ting er hele:** en hel and eller kylling er én fugl, en vaniljestang vejer 2,5 g, et bæger creme fraiche er et almindeligt bæger, og 11 gyoza er 2 poser. Det, retten selv giver (fond fra anden, pastavand), bliver ikke købt.
- **Køkkenmål i opskriften:** "2½ spsk", "½ dl" og "310 g" i stedet for "37,5 ml" og "312 g".
- **En pakke kød eller fisk, der er langt større end retterne bruger**, bliver nævnt på planen.
- **Tjek hjemme** har *Har* og *Mangler*, og basisvarer, der ikke passer til en allergi, står som "mel (glutenfri)".

### Allergier
- **REMA's egen ingrediensliste bliver læst** for varer fra REMA, når nogen i familien ikke tåler noget. Varen viser listen under **Ingredienser** med allergenerne fremhævet som hos REMA og jeres egne i rødt.
- **Har eller måske:** en vare, der har det i, sendes ikke uden jeres ja, og et ja gælder den vare, I så. En vare, der måske har det, bliver købt med "Læs på pakken".
- **Mange flere varer bliver kendt på navnet:** bouillon (selleri), pesto (mælk og nødder), remoulade (æg og sennep), pizza, nuggets, frisk pasta med æg, ost efter fedtprocent ("45+"), stavefejl som "spagetti" og "parmasan", ord skrevet i to dele ("karry sauce"), E-numre som "E 220" og ingredienslister på engelsk.
- **Det, I selv vælger, får en advarsel med det samme**, der hvor I valgte det (rød besked, svar fra servicen og en besked til telefonen). Faste varer og varer, I valgte, før en allergi kom til, venter på jeres ja – også efter Fortryd, et butiksskift og opdateringen fra 3.1.
- **Retten bliver tjekket på det hele:** ingredienser, noter, navn, fremgangsmåde og tip, også frostretter og rester. "Steg i smør", aioli og pesto i trinene tæller, og en fri vare (fx kokosfløde) gør kun sin egen ingrediens fri.
- **Et ja gælder den vare og den ret, I så**, i den butik I så den i. Et ja fra en skærm, der ikke er opdateret, bliver afvist med "Dagen har fået en anden ret, end I så".
- **"(glutenfri)" og andre fri-for-ord følger med** på alle veje, en vare sendes ad som tekst (REMA-appen, Lister, eTilbudsavis og andre butikker). Familiens allergier gælder i alle butikker, også en butik, I har forladt.
- **Retter, der ikke passer, bliver ikke valgt.** En opskrift fra en madside med det i ingredienserne eller trinene bliver sprunget over, og en ret, der ikke kan købes sikkert, bliver skiftet ud. Kommer allergien til bagefter, får retten "Skift ret" og "Vi laver den alligevel".
- Andre allergier forstås i hele sætninger ("allergisk over for kylling"), og under feltet står, hvad Middagsro leder efter.
- **Planen siger, hvad den er tjekket for**, og hver vare, om REMA's ingrediensliste er læst.
- **Det kan ikke vides:** lupin, honning, gelatine og "ikke stærkt" bliver kun læst på navnet, og at intet er fundet, er intet løfte.

### Indkøbslisten og sending
- **Én liste, der følger retterne.** Hver ændring – skift, slet, flyt, rester, gæster, *Har det* – regner listen ud igen. Mangler der mere, kommer det som en ekstra linje. Skal der bruges mindre, bliver det, der er sendt og ikke købt, taget af butikkens liste.
- **To telefoner:** den anden telefon viser ændringen med det samme, og trykker I på noget, der lige er ændret, står der "ændret på en anden skærm". Ændringer venter på hinanden, så ingen går tabt.
- **Intet købes to gange.** Hver vare bliver noteret, før butikken får den, så et tabt svar, en genstart eller et strømsvigt midt i en sending ikke giver dobbelt.
- **Når butikken ikke svarer:** "3 varer blev ikke fundet, fordi REMA ikke svarede" med *Prøv igen*. Det, butikken ikke tog af listen, bliver prøvet igen hvert 20. minut, og efter en dag får I besked. En natlig sending, der fejler, bliver prøvet igen hver time.
- **En sendt vare beholder det navn, den blev sendt med**, så den altid kan tages af listen igen, også når en allergi kommer til bagefter.
- **eTilbudsavis:** en vare er enten på eTilbudsavis eller på butikkens liste, aldrig begge. En sending, der fejler, eller et log ud gør varerne klar til butikken igen.
- **Ændres husstanden, følger planerne med med det samme**, gemt i samme omgang, så et strømsvigt ikke kan skille dem ad.
- **Fortryd i stedet for "Er du sikker?"** efter slet, spring over, rester, skift og flyt. Fortryd tager kun den ene ændring tilbage; det, der er sendt eller købt imens, bliver stående. *Genskab seneste kurv* er væk.
- **Én sending:** *Send til butik* lægger varerne på Lister og spørger i samme ark **Send dem til REMA-appen nu** eller *Ikke nu*. Valget bliver husket.
- **"Sendt ✓" betyder, at det er i appen.** Venter noget stadig, står der "3 varer mangler i REMA-appen" med en knap.
- **Usikre varer bliver besvaret i sendearket:** *✓ Rigtig*, *Forkert vare* (viser valgene) eller *Har det*.
- **Slet, spring over og skift siger, hvad der skete i appen** ("7 varer er taget af REMA-appen").
- En vare, der er sendt, kan ikke få nyt antal eller ny vare i Middagsro. Flyttes den til en anden butik, bliver den taget af den første butiks liste først.
- **Lister viser planens pris** for en vare til indkøbsdagen, så Madplan og Lister er enige.
- Varer fra butikkens app har billeder på Lister.
- En fuld disk bliver sagt, i stedet for at noget forsvinder. Kun administratorer kan ændre logins, butik og eTilbudsavis-konto.

### Skærmene
- **En ny familie bliver spurgt først:** hvem spiser med (voksne, børn og alder), hvad I ikke kan tåle, og hvilke madsider. Så bliver planen lavet.
- **Dagene står først**, så den første ret kan ses på en lille telefon.
- **En ret åbner som sin opskrift** med *Skift*, *Flyt*, *Rester* og *Mere*, og *Lav mad* åbner opskriften i store typer øverst. Tomme dage siger *Tilføj middag*.
- **Rester siger, hvad de er til:** "Mængderne er til 3 aftener: onsdag, fredag og lørdag".
- **Intet går tabt:** et antal bliver gemt, når I holder op med at trykke, og ønsker bliver gemt som kladde. Madsider i indstillingerne bliver gemt, når de krydses af, og forlader I siden med noget, der ikke er gemt, får I *Gem*.
- **Advarsel, før en plan, der ikke er sendt, bliver erstattet**, med "Start lørdag i stedet", når det kan lade sig gøre. Hurtig tilføj går til den plan, der vises.
- **Fejl på dansk** overalt, også på kortene.
- Bedre kontrast, større knapper på touch, tastatur (fokus og Escape) og mindre bevægelse, når telefonen beder om det. Madplan viser én besked ad gangen.
- Spar, Sundhed og Forside siger kun det, der er sandt, og der er ingen budgettale i butikker uden priser.

### Notes
- Beta.
- **Familien er den samme i alle butikker.** Hvem der spiser med, allergier, ønsker og regler gælder i alle jeres butikker, og den nyeste ændring vinder – også efter et strømsvigt, eller når en butik starter sent.
- **Fra 3.2.1 og tilbage igen:** en fil fra en ældre version kan ikke sige, hvor ny den er. Så gælder den valgte butiks familie, og alle allergier fra alle butikkerne bliver taget med. Har I fjernet en allergi i den ældre version, kan den komme igen én gang – fjern den igen i betaen.
- **Det tjekkes ikke:** andre butikker end REMA bliver kun læst på varens navn, og en vare, der måske har noget i, bliver købt. Læs altid på pakken.
- En madplan, der er lavet før opdateringen, beholder sine varer; de bliver ikke valgt om. Ændrer I i den, følger listen retterne derfra, og det, I har slettet, kommer ikke igen.
- AI'ens svar bag de sidste 12 madplaner gemmes i jeres Home Assistant, så fejl kan findes. De sendes ingen steder.

## [3.2.1] - 2026-12-19

### Added
- **Besked under Reparationer**, når REMA 1000 beder om robottjek, og appen »Middagsro login« ikke er installeret. Den forklarer, hvordan appen tilføjes, og forsvinder, når appen er der.
- README forklarer robottjekket og appen.

## [3.2.0] - 2026-12-19

### Added
- **Login-hjælper til REMA 1000.** REMA beder nu om et robottjek, som kun en browser kan klare. Appen "Middagsro login" er den browser. Tilføj repoet under Indstillinger › Apps › App store › ⋮ › Repositories (https://github.com/Dinnsen/ha-middagsro), installer "Middagsro login" og start den. Middagsro bruger den kun, når loginet uden browser bliver stoppet. E-mail og adgangskode sendes til appen over Home Assistants interne netværk ved hvert login og gemmes ikke der.
- **REMA-sessionen bliver gemt**, så en genstart af Home Assistant ikke kræver et nyt login. Middagsro logger kun ind igen, når sessionen er udløbet.

### Notes
- Sessionen tages ikke med i diagnostik.

## [3.1.6] - 2026-12-19

### Fixed
- **REMA 1000 stopper loginet med et robottjek.** Siden natten til den 19. december svarer REMAs login med en side, der kun kan køres i en browser. Middagsro siger det nu klart i stedet for at give en uforståelig fejl, og spørger ikke igen med det samme. Middagsro prøver selv igen senere.
- Søgningen siger også, hvilken butik I bruger, når I ikke har valgt en, og den første butik ikke virker.

## [3.1.5] - 2026-12-19

### Fixed
- **REMA 1000 kunne ikke logge ind** ("Login response had no redirect_uri"). REMA har ændret svaret fra deres login. Middagsro finder nu videre, også når svaret ser anderledes ud, og prøver ellers at logge ind igen, som en browser gør. Det samme gælder login til kvitteringer.

### Added
- Søgningen fortæller, hvilken butik varen er fra, og hvilken butik I har valgt, hvis den ikke virker lige nu. Hverdagsro bruger det til at vise butikken ved varerne.

### Notes
- Virker loginet stadig ikke, skriver Middagsro i loggen, hvordan REMAs svar så ud. Kun navnene på felterne kommer med, aldrig e-mail, adgangskode eller koder. Beder REMA om en kode på e-mail eller SMS, siger fejlen det.

## [3.1.4] - 2026-12-17

### Added
- **Allergier og fravalg stopper varen.** Hver vare på listen bliver tjekket, uanset om den kom fra AI'en, en opskrift, et tilbud eller et tidligere valg. Passer den ikke, bliver den vist med grunden og sendes ikke, før I siger ja. Et ja til en allergi gælder kun den ene gang. Det samme gælder, når "glutenfri rasp" er blevet til almindelig rasp. Middagsro læser kun varens navn og mærker, så læs altid på pakken.
- Det, I selv skriver under andre allergier og fravalg ("kiwi"), bliver også tjekket.
- Har I gluten- eller laktoseallergi, står der "Spaghetti (glutenfri)" på lister uden varer, f.eks. Lidl og Netto.

### Fixed
- **Alle aviser på indkøbsdagen bliver brugt.** En plan fra den 20. december kan laves nu, og den ser både uge 51 og uge 52. Et tilbud vælges kun, når det er den rigtige slags vare.
- **Forkert antal.** Havde I sat antallet på en vare og skiftede en ret med samme vare, kunne gram blive til pakker: 400 g blev til 400 pakker.
- **Manglende mad.** En dag, der blev taget tilbage, kunne mangle varer, den delte med en anden dag. Det gjaldt også varer sendt til eTilbudsavis.
- **Intet købes to gange**, når Home Assistant genstarter midt i en sending, eller når den ene telefon sender, mens den anden opdaterer planen.
- En vare, butikken ikke længere har, stopper ikke resten af listen. Den sættes på som tekst.
- **Fortryd** efter Tøm virker, også når begge telefoner har tømt, eller når eTilbudsavis ikke svarede første gang.
- **Opdater madplan** beholder de varer, I selv har tilføjet, og den gamle plan bliver ikke slettet, hvis AI'en svarer tomt.
- Indstillinger gemt fra den ene telefon sletter ikke det, den anden lige har gemt.
- **Den rigtige pasta på listen.** Skrev AI'en bare "Pasta", blev opskriftens "Fettuccine spinat pasta" til almindelige pastaskruer. Nu bestemmer jeres egen opskrift, hvilken slags der købes, og to slags pasta slås ikke længere sammen til én vare. Det samme gælder rød og grøn pesto.
- **Altid præcis denne** på en opskrifts vare blev ikke fulgt, når AI'en selv havde en linje til varen. Nu kommer den valgte vare på listen, både i en ny madplan og når I skifter en ret.
- Tomatpasta bliver købt som tomatpuré, ikke som pasta.

### Notes
- Nye planer bruger rettelserne. I en plan, der er lavet før, bliver varerne tjekket for allergier, men ikke valgt om.

## [3.1.4b2] - 2026-12-16

### Added
- **Allergier og fravalg stopper varen.** Hver vare på listen bliver tjekket, uanset om den kom fra AI'en, en opskrift, et tilbud eller et tidligere valg. Passer den ikke, bliver den vist med grunden og sendes ikke, før I siger ja. Et ja til en allergi gælder kun den ene gang. Det samme gælder, når "glutenfri rasp" er blevet til almindelig rasp. Middagsro læser kun varens navn og mærker, så læs altid på pakken.
- Det, I selv skriver under andre allergier og fravalg ("kiwi"), bliver også tjekket.
- Har I gluten- eller laktoseallergi, står der "Spaghetti (glutenfri)" på lister uden varer, f.eks. Lidl og Netto.

### Fixed
- **Alle aviser på indkøbsdagen bliver brugt.** En plan fra den 20. december kan laves nu, og den ser både uge 51 og uge 52. Et tilbud vælges kun, når det er den rigtige slags vare.
- **Forkert antal.** Havde I sat antallet på en vare og skiftede en ret med samme vare, kunne gram blive til pakker: 400 g blev til 400 pakker.
- **Manglende mad.** En dag, der blev taget tilbage, kunne mangle varer, den delte med en anden dag. Det gjaldt også varer sendt til eTilbudsavis.
- **Intet købes to gange**, når Home Assistant genstarter midt i en sending, eller når den ene telefon sender, mens den anden opdaterer planen.
- En vare, butikken ikke længere har, stopper ikke resten af listen. Den sættes på som tekst.
- **Fortryd** efter Tøm virker, også når begge telefoner har tømt, eller når eTilbudsavis ikke svarede første gang.
- **Opdater madplan** beholder de varer, I selv har tilføjet, og den gamle plan bliver ikke slettet, hvis AI'en svarer tomt.
- Indstillinger gemt fra den ene telefon sletter ikke det, den anden lige har gemt.

### Notes
- Beta. Nye planer bruger rettelserne. I en plan, der er lavet før, bliver varerne tjekket for allergier, men ikke valgt om.

## [3.1.4b1] - 2026-12-16

### Fixed
- **Den rigtige pasta på listen.** Skrev AI'en bare "Pasta", blev opskriftens "Fettuccine spinat pasta" til almindelige pastaskruer. Nu bestemmer jeres egen opskrift, hvilken slags der købes, og to slags pasta slås ikke længere sammen til én vare. Det samme gælder rød og grøn pesto.
- **Altid præcis denne** på en opskrifts vare blev ikke fulgt, når AI'en selv havde en linje til varen. Nu kommer den valgte vare på listen, både i en ny madplan og når I skifter en ret.
- Tomatpasta bliver købt som tomatpuré, ikke som pasta.

### Notes
- Beta. Madplaner, der allerede er lavet, ændres ikke.

## [3.1.3] - 2026-12-16

### Fixed
- **Tilbud fra jeres egen butik mistede linket i eTilbudsavis.** Varen kom kun med som tekst, uden pris, billede og udløbsdato. Nu bliver den koblet til tilbuddet igen, også når den først har ligget på butikkens liste i Middagsro. REMA 1000's varer findes ud fra varenummeret, andre ud fra tilbuddets præcise navn.
- Det samme gælder en vare, der flyttes til en anden butik, når der ingen madplan er.

### Notes
- Varer, der allerede ligger i eTilbudsavis uden link, skal slettes og tilføjes igen.

## [3.1.3b1] - 2026-12-15

### Fixed
- **Tilbud fra jeres egen butik mistede linket i eTilbudsavis.** Varen kom kun med som tekst, uden pris, billede og udløbsdato. Nu bliver den koblet til tilbuddet igen, også når den først har ligget på butikkens liste i Middagsro. REMA 1000's varer findes ud fra varenummeret, andre ud fra tilbuddets præcise navn.
- Det samme gælder en vare, der flyttes til en anden butik, når der ingen madplan er.

### Notes
- Beta. Varer, der allerede ligger i eTilbudsavis uden link, skal slettes og tilføjes igen.

## [3.1.2] - 2026-12-15

### Changed
- **Indkøb har fire faner: Madplan, Lister, Spar og Tilbud.**
  - **Madplan** er madplanens egen indkøbsliste, som den var før 3.1.1: kategorier, *billigere i Lidl*, ret, skift og slet. Øverst skifter I mellem denne og næste uge. En ny madplan ryger ikke længere direkte på butikkernes lister.
  - **Send til butik** sender madplanens varer derhen, hvor de er billigst, eller alt til én butik, med prisen for hver. Varerne kommer på butikkens liste under Lister. *Genskab seneste kurv* tager dem tilbage.
  - **Lister** har én liste pr. butik med alt, der er sendt fra madplanerne, og jeres egne varer. Det står ved varen, hvilken madplan den kommer fra.
  - **Send varer** sender en butiks liste til butikkens app eller til eTilbudsavis, og flytter det, der ligger det andet sted, med.
  - **Spar** regner på alt i Lister: hvad det koster samlet og i hver butik, hvad der er billigere andre steder, og hvad det hele koster i én butik.

### Added
- **Opdatér** henter listen i eTilbudsavis igen, og der står, hvornår den sidst blev hentet.
- **Tidligere madplan:** Laver I en ny madplan for de samme dage, spørger Lister, om varerne fra den gamle skal fjernes, også i REMA-appen og eTilbudsavis.
- En vare på en liste kan købes i en anden butik, også når den er sendt.

### Fixed
- Opskrifter med "13 stk" tortillas, pitabrød eller boller gav én pakke pr. stykke. Nu regnes der med, hvor mange der er i en pakke.

### Notes
- Varer fra madplanen, der ikke er sendt, ligger efter opdateringen under fanen Madplan.
- En madplan, der allerede er lavet, beholder sit antal pakker, til I retter det eller laver planen igen.
- Åbn Middagsro på ny efter opdateringen, hvis den gamle Indkøb-side stadig vises.

## [3.1.2b1] - 2026-12-15

### Changed
- **Indkøb har fire faner: Madplan, Lister, Spar og Tilbud.**
  - **Madplan** er madplanens egen indkøbsliste, som den var før 3.1.1: kategorier, *billigere i Lidl*, ret, skift og slet. Øverst skifter I mellem denne og næste uge. En ny madplan ryger ikke længere direkte på butikkernes lister.
  - **Send til butik** sender madplanens varer derhen, hvor de er billigst, eller alt til én butik, med prisen for hver. Varerne kommer på butikkens liste under Lister. *Genskab seneste kurv* tager dem tilbage.
  - **Lister** har én liste pr. butik med alt, der er sendt fra madplanerne, og jeres egne varer. Det står ved varen, hvilken madplan den kommer fra.
  - **Send varer** sender en butiks liste til butikkens app eller til eTilbudsavis, og flytter det, der ligger det andet sted, med.
  - **Spar** regner på alt i Lister: hvad det koster samlet og i hver butik, hvad der er billigere andre steder, og hvad det hele koster i én butik.

### Added
- **Opdatér** henter listen i eTilbudsavis igen, og der står, hvornår den sidst blev hentet.
- **Tidligere madplan:** Laver I en ny madplan for de samme dage, spørger Lister, om varerne fra den gamle skal fjernes, også i REMA-appen og eTilbudsavis.
- En vare på en liste kan købes i en anden butik, også når den er sendt.

### Fixed
- Opskrifter med "13 stk" tortillas, pitabrød eller boller gav én pakke pr. stykke. Nu regnes der med, hvor mange der er i en pakke.

### Notes
- Beta. Varer på madplanens liste, der ikke er sendt, ligger efter opdateringen under fanen Madplan.

## [3.1.1] - 2026-12-15

Denne udgave samler betaerne 3.1.1b1–3.1.1b8; detaljerne står under hver beta nedenfor.

### Added
- **Ny Indkøb-side: én liste, alle butikker.** Madplanens varer, REMA-appens liste (eller butikkens kurv), de andre butikkers varer og listen i eTilbudsavis står samlet, delt op efter butik (3.1.1b3):
  - **Tilføj vare** søger i alle jeres butikker på én gang.
  - **Send** hver butik for sig eller det hele på én gang: til REMA-appen, BilkaToGo-kurven eller eTilbudsavis.
  - **Handl nu** viser én butik ad gangen, sorteret efter afdeling, til brug i butikken.
  - **Ryd indkøbslisten** fjerner det købte eller tømmer det hele, og det kan fortrydes.
- **Indkøbslisten i eTilbudsavis, begge veje (forsøg).** Log ind med en kode på e-mail under Indstillinger › eTilbudsavis og vælg en liste. Så kan familien se og krydse af uden Home Assistant. Listen kan tages ud af Middagsro igen (3.1.1b1–b4).
- **Butikker uden login:** varer fra søgningen kan sættes direkte på indkøbslisten, også uden en madplan (3.1.1b2).

### Changed
- **Flere muligheder** på Indkøb er kortere og siger, hvad punkterne bruges til. *Del jeres valg* og *Gem som testsag* ligger nederst under Indstillinger (3.1.1b8).

### Fixed
- **"Hvad koster kurven andre steder?"** sammenligner nu samme slags vare, samme mængde og økologisk mod økologisk. Usikre varer er markeret, og det, en butik ikke har, står for sig (3.1.1b3–b7).
- **Nemlig.com** fandt ingen varer i søgningen, og hakkede tomater, tomatpuré og passata blev aldrig fundet (3.1.1b2–b3).
- **REMA 1000 som ekstra butik** kan gemmes, når I handler i en anden butik (3.1.1b1).
- **Billeder på iPhone og i Safari** bliver i deres felt og skæres ikke af (3.1.1b8).

### Notes
- eTilbudsavis har ingen officiel adgang til indkøbslisterne. Forbindelsen bruger de samme kald som deres hjemmeside og kan holde op med at virke. Den er slået fra, til I logger ind.
- Åbn Middagsro på ny efter opdateringen, hvis den gamle Indkøb-side stadig vises.

## [3.1.1b8] - 2026-12-15

### Changed
- **Flere muligheder** på Indkøb er kortere og siger, hvad punkterne bruges til: *Mangler I basisvarer?*, *Opdatér tilbudspriser*, *Find varer og priser igen*, *Gem rester i spisekammeret* og *Send de seneste varer igen*. *Hent eTilbudsavis igen* er væk, for listen læses af sig selv hvert 5. minut, og når Middagsro åbnes. *Del jeres valg* og *Gem som testsag* ligger nu nederst under Indstillinger.

### Fixed
- **Billeder på iPhone og i Safari:** høje varebilleder (mælk, purløg, pasta) voksede ud over deres felt og dækkede naboen i Handl nu og på indkøbslisten. I favoritter, tilbud og søgeresultater blev de skåret af. Nu bliver de i feltet og vises hele.

### Notes
- Beta.

## [3.1.1b7] - 2026-12-15

### Fixed
- **Prissammenligningen:** en ret med varen i er ikke varen ("Fiskefrikadeller m. laks" for laks, som 3.1.1b6 kunne vælge). Nemlig.com og Bilka skriver "m." for "med", og det forstås nu. Laksefilet findes også, når butikken kun kender ordet i ental, og tørre lasagneplader vælges frem for friske.

### Notes
- Beta. Hele ugekurven er nu en fast test mod søgesvar fra Nemlig.com og Bilka, sammen med de varer, der ligner.

## [3.1.1b6] - 2026-12-15

### Fixed
- **Prissammenligningen** ser på flere af butikkens søgeresultater og tager den billigste af de varer, der sikkert er den rigtige. Nemlig.com viser mange slags røget laks før laksefileterne, så den billigste filet blev overset.

### Notes
- Beta.

## [3.1.1b5] - 2026-12-15

### Fixed
- **Prissammenligningen:** rettelsen i 3.1.1b4 kunne vælge en helt anden vare, når butikken kun havde varen økologisk (citronkiks for en citron, penne for fettuccine). Nu vælges den ikke-økologiske kun, når det er samme slags vare.

### Notes
- Beta. Hele ugekurven er nu efterprøvet mod Nemlig.coms egne søgesvar og ligger som en fast test.

## [3.1.1b4] - 2026-12-15

### Fixed
- **Prissammenligningen rammer flere varer rigtigt** (fundet med en rigtig ugekurv efter 3.1.1b3): revet mozzarella bliver revet, "4,0 %" og "4 %" er det samme, oksekød bliver ikke til okse- og grisekød, og en vare, der ikke er økologisk hos jer, sammenlignes med en, der heller ikke er det. Laksestykker og pesto findes hos Bilka.
- **Efter en genstart** manglede de varer på listen, der var sendt til eTilbudsavis, indtil den blev læst igen. Nu læses den med det samme, og varerne vises imens.

### Notes
- Beta.

## [3.1.1b3] - 2026-12-15

### Added
- **Ny Indkøb-side: én liste, alle butikker.** Madplanens varer, REMA-appens liste (eller butikkens kurv), de andre butikkers lister og listen i eTilbudsavis står nu samlet, delt op efter butik, i stedet for under hinanden hver for sig.
  - **Tilføj vare** øverst søger i alle jeres butikker på én gang. Plus lægger varen på listen under den rigtige butik. I kan også bare skrive en vare og vælge butik.
  - **Send** hver butik for sig eller det hele på én gang, og vælg hvorhen: REMA-appen, BilkaToGo-kurven, eTilbudsavis eller ingen steder. Valget huskes.
  - **De andre butikkers varer kan sendes.** Bilkas varer kan lægges i jeres BilkaToGo-kurv, når Bilka også er sat op i Middagsro.
  - **Handl nu:** til brug i butikken, med én butik ad gangen og store rækker sorteret efter afdeling. Til sidst konteres beløbet på bonen.
  - **Ryd indkøbslisten:** fjern det købte eller tøm det hele, også i REMA-appen og eTilbudsavis. Det kan fortrydes, og madplanens varer kan hentes igen.
  - **Spar** og **Tilbud** har hver sin fane; på computer står de ved siden af listen.
- Alt på listen kan krydses af, rettes og slettes i Middagsro, også det, der allerede er sendt.

### Changed
- *Fjern* på eTilbudsavis-listen under Indkøb er væk. Listen tages ud af Middagsro under Indstillinger › eTilbudsavis.

### Fixed
- **"Hvad koster kurven andre steder?" sammenlignede ikke de samme varer.** Den tog butikkens første søgeresultat, så laks blev til røget laks og karry til karrypasta. Nu findes varerne efter madplanens egne regler: samme slags, samme mængde, samme fedtprocent og økologisk mod økologisk. Det, en butik ikke har, står for sig og regnes med til prisen hos jer, og usikre varer er markeret.
- **Hakkede tomater, tomatpuré og passata** blev aldrig fundet hos Nemlig.com.
- **Mængder forsvandt i eTilbudsavis.** Størrelsen ("Laks · 225 g") står nu i varens navn, for listen gemmer ikke noter.

### Notes
- Beta.

## [3.1.1b2] - 2026-12-15

### Added
- **eTilbudsavis: fjern listen.** *Fjern* på listen under Indkøb (og *Fjern listen* under Indstillinger › eTilbudsavis) tager den ud af Middagsro, så den ikke vises eller sendes til. Listen i eTilbudsavis bliver, som den er, og I kan vælge en igen senere. *Afbryd* hedder nu *Log ud*.

### Fixed
- **Nemlig.com fandt ingen varer.** Søgningen læste leveringszone og tidspunkt fra en side, der nu kan svare med en almindelig webside. Kan den ikke læses, bruges jeres egen kurv hos Nemlig.com.
- **"Hvad koster kurven andre steder?"** viste 0,00 kr. og en besparelse, når en butik slet ikke kunne søges. Nu står der, at butikken ikke svarede, med *Prøv igen*.
- **Butik uden login (#107):** en vare fra søgningen kan sættes **direkte på indkøbslisten** med *+ Indkøbslisten*, og Hurtig-knappen sætter den dér med det samme. Beskeden siger nu, når en vare kun er lagt i madplanens kurv.
- **Uden madplan** kan varer stadig søges frem og sættes på indkøbslisten.

### Notes
- Beta.

## [3.1.1b1] - 2026-12-15

### Added
- **Indkøbslisten i eTilbudsavis (forsøg).** Under **Indstillinger › eTilbudsavis** logger I ind med en kode på e-mail og vælger en liste. Så kan I under Indkøb trykke *Send til eTilbudsavis*, og hele madplanens indkøb kommer på listen på én gang – også til dem i familien, der ikke bruger Home Assistant:
  - Hver vare står under sin butik, og en tilbudsvare står med sit tilbud og sin pris.
  - **Begge veje:** flueben og antal på de andre butikkers varer følger med til og fra Middagsro. Hele listen vises under Indkøb og kan krydses af dér – også det, familien selv har skrevet på.
  - Slettes eller flyttes en vare i Middagsro, forsvinder den fra listen. Det, der er købt, og familiens egne varer røres ikke.
  - Ingen vare sendes to gange, heller ikke når et svar går tabt. Kun det, der kan læses tilbage fra listen, tæller som sendt.

### Fixed
- **REMA 1000 som ekstra butik.** Handler I i en anden butik end REMA 1000, kunne fluebenet ved REMA under *Andre butikker* ikke gemmes. Nu gemmes det, og REMA er med i søgning, sammenligning, overvågning, madplan på tværs og egen indkøbsliste.
- **Andre butikker:** den butik, I handler i, står ikke længere på listen over andre butikker.
- **Overvågning:** tilbud fra jeres egen butik stod som REMA 1000's, også når I handler i en anden butik.

### Notes
- Beta. eTilbudsavis har ingen officiel adgang til indkøbslisterne. Forbindelsen bruger de samme kald som deres hjemmeside og kan holde op med at virke. Den er slået fra, til I logger ind. Prøv den gerne på en særskilt liste først.

## [3.1.0] - 2026-11-30

Denne udgave samler betaerne 3.1.0b1–3.1.0b5; detaljerne står under hver beta nedenfor.

### Added
- **Hurtig-knappen (+)** på alle sider: ét felt, der både konterer et beløb og sætter varer på listen, med *Ofte købt* som billeder (3.1.0b1–b3).
- **Højtidspynt på forsiden** og **Indstillinger › Højtider og mærkedage** (3.1.0b4).
- **Rigtige gebyrer i "Hvad koster kurven andre steder?"**: levering, pakkeservice, poser, pant og minimumskøb fra jeres egen kurv, og Nemlig.com's billigste ledige leveringstid (3.1.0b5).
- **Alle Nemlig.com-tilbud** fra kategorisiderne, og **max pr. ordre** på tilbud regnes med i prisen (3.1.0b5).
- **Login gemmes som session i stedet for kodeord** for Nemlig.com og BilkaToGo (3.1.0b5).

### Fixed
- Nemlig.com: rigtig pris på tilbud, "Discount"-mærket er ikke et tilbud, ingen 0-kr.-gaver og ingen udsolgte varer (3.1.0b5).
- Bilka: tilbud findes igen i søgningen (3.1.0b5).
- REMA 1000: login går ikke i stå, når sessionen er slut, og ingen dobbelte varer efter timeout (3.1.0b5).
- BilkaToGo: udløbet session logger stille ind igen, rate-limit er ikke "forkert kodeord", og hjemlevering flyttes aldrig til afhentning (3.1.0b5).
- Nemlig.com: aldrig en anonym kurv (3.1.0b5).

### Notes
- Nemlig.com og BilkaToGo: kodeordet fjernes fra opsætningen efter første login. Afslutter butikken sessionen, beder Home Assistant om det igen.

## [3.1.0b5] - 2026-11-30

### Fixed
- **Nemlig.com: rigtig pris på tilbud.** Ved rabat-kampagner er `Price` prisen *før* tilbud – nu bruges den pris, kurven tager (`CampaignPrice`), også når den er højere ("God pris", som så ikke er et tilbud). Mængdetilbud ("3 for 48 kr.") bruger `TotalPrice`.
- **Nemlig.com:** mærket "Discount" alene er Nemligs faste mærke og tæller ikke længere som tilbud. Gratis varer (gave til ordren) giver ikke længere en pris på 0 kr. Udsolgte varer vælges ikke.
- **Bilka: tilbud blev aldrig fundet i søgningen.** Normalprisen blev læst fra `beforePrice`, som altid er 0. Nu er normalprisen varens pris uden tilbud, og tilbudsteksten ("Skarp pris", "Mix 10 for 25,00") afgør, om den er på tilbud.
- **REMA 1000: login gik i stå, når sessionen var slut.** REMA svarer 500 (ikke 401) på en udløbet session. To 500 i træk ved fornyelse giver nu et nyt login i stedet for fejl, til Home Assistant genstartes.
- **BilkaToGo: ingen unødvendig "log ind igen".** En udløbet session (HTTP 200 med "Du er ikke logget ind") logger stille ind igen. Salling Groups rate-limit og serverfejl betyder "prøv igen", ikke forkert kodeord.
- **Nemlig.com: en død session lægger aldrig varer i en anonym kurv.** Kurven tjekkes for kontoens e-mail, før der læses eller skrives.
- **REMA 1000: ingen dobbelte varer efter timeout.** Går en tilføjelse tabt på vejen, læses listen, før nogen prøver igen.
- **BilkaToGo: hjemlevering flyttes aldrig til afhentning.** Er kurven sat til hjemlevering, skifter Middagsro ikke varehus i appen.
- BilkaToGo's `cart`-cookie sendes aldrig med ved login (den kunne erstatte kontoens kurv).

### Added
- **Rigtige gebyrer i "Hvad koster kurven andre steder?".** Med login læses levering, poser/pakkeservice, emballage, pant og minimumskøb fra jeres egen kurv, og for Nemlig.com den billigste ledige leveringstid. Mangler minimumskøbet, står det på linjen. Uden login bruges skønnet som før.
- **Alle Nemlig.com-tilbud.** Ud over tilbudslisterne læses hver kategoris egen tilbudsside (frugt og grønt, mejeri, drikkevarer …), så tilbud uden for de faste lister kommer med.
- **Max pr. ordre** på tilbud (Nemlig og Bilka) regnes med i prisen: ud over grænsen koster varen normalpris.
- **Login gemmes som session i stedet for kodeord** for Nemlig.com (login-cookien) og BilkaToGo (login-tokenet). Kodeordet fjernes fra opsætningen efter første login; afslutter butikken sessionen, beder Home Assistant om det igen. REMA 1000 beholder kodeordet, fordi kvitteringerne kræver det.
- En test sikrer, at Middagsro aldrig får kald til bestilling, betaling eller valg af leveringstid.

### Changed
- REMA 1000-login følger kun redirects til REMA's egne sider.
- Beløb afrundes til hele øre (halvt op).

### Notes
- Beta. BilkaToGo's login-token har en levetid, butikken bestemmer – beder Home Assistant ofte om kodeordet, så sig til.

## [3.1.0b4] - 2026-11-29

### Added
- **Højtidspynt på forsiden**, som i Hverdagsro og EV Planner. Gaden pynter selv op til jul, nytår, fastelavn, påske, halloween, fødselsdage, grundlovsdag, Sankt Hans, valentinsdag, årsdag og bryllupsdag:
  - Jul: sne på tagene, lyskæder, pyntede træer med stjerne, kranse på dørene og julemanden i kanen med rensdyr over himlen.
  - Nytår: fyrværkeri og konfetti. Halloween: lysende græskar, et spøgelse og flagermus, der flyver over himlen. Sankt Hans: bål og heksen på sin kost.
  - Fødselsdage, grundlovsdag og bryllupsdag: dannebrog på flagstangen (står stille), flag på snore, balloner og æresport.
  - Fastelavn, påske, valentinsdag og årsdag: vimpler, tønde, æg og påskeliljer, hjerter.
- **Indstillinger › Højtider og mærkedage** (også i profilmenuen): hver dag kan slås til og fra, og *Tilpas* giver dage før og efter. Årsdag og bryllupsdag får en dato, fødselsdage en liste over personer. Den dag, der er pyntet nu, er mærket *Nu*. Samme standarder som EV Planner – jul er fx pyntet 1.–28. december.

### Notes
- Beta. Pynten ændrer ikke himlen, som stadig følger uret, og en telefon med reduceret bevægelse viser pynten uden animation.

## [3.1.0b3] - 2026-11-20

### Fixed
- Hurtig › Ofte købt: høje varebilleder (agurk, mælkekarton) stak ud af rammen og over navnene. Billederne holdes nu inde i deres felt – også i søgeresultaterne.
- Hurtig-linjen ligger tættere på telefonens tastatur (intet ekstra mellemrum til hjemmelinjen, når tastaturet er oppe).

### Notes
- Beta.

## [3.1.0b2] - 2026-11-20

### Changed
- **Hurtig er gjort hurtigere.** Et tryk på + folder knappen ud til en søgelinje med tastaturet klar – ingen menu imellem. Ét felt gør begge dele:
  - Skriv et **tal** (fx 249,50), så står der "Kontér 249,50 kr. på uge 47 · 751 kr. tilbage bagefter" – Enter, og det er konteret (med Fortryd).
  - Skriv en **vare**, så kommer REMA's varer, mens du skriver. Enter sætter den øverste på listen, piletasterne vælger en anden, og "2 mælk" eller "mælk x2" sætter to på.
  - **Ofte købt** ligger klar som billeder: ét tryk, og varen er på listen. Et tal på billedet viser, hvor mange du har sat på.
  - Feltet tømmes og bliver klar efter hver vare, og et grønt flueben med antallet viser, hvad der er tilføjet. Linjen ligger lige over telefonens tastatur.
- På computeren åbner **/** Hurtig, og Escape lukker den.
- `middagsro/items/images` kan med `products: true` svare med selve varen (id, navn, billede, pris), så en kvitteringslinje kan sættes direkte på listen.

### Notes
- Beta.

## [3.1.0b1] - 2026-11-20

### Added
- **Hurtig-knappen (+)** nederst til højre på alle sider, som i Hverdagsro. Den folder to handlinger ud:
  - **Kontér beløb:** viser, hvad der er tilbage i ugen, åbner med tastaturet klar, har +50/+100/+250/+500 og konterer med Enter eller ét tryk.
  - **Tilføj vare:** søger i REMA's varer, mens du skriver, og har jeres ofte købte varer som genveje. Arket bliver åbent med feltet klar, så flere varer kan tilføjes i træk, og "Tilføjet nu" viser, hvad der er sat på listen.
- Mens arket er åbent, vises bekræftelsen øverst, så den ikke dækker det, du trykker på.

### Notes
- Beta.

## [3.0.0] - 2026-11-19

Middagsro 3 – et helt nyt panel. Denne udgave samler betaerne 2.20.0b1–3.0.0b4; detaljerne står under hver beta nedenfor.

### Added
- **Ny forside** med en levende gade i toppen, ugens madbudget med kontering, ugens aftensmad som tallerkener (fra i dag) og lyn-tilføj til REMA-listen.
- **Nyt design overalt:** header på alle sider, svævende fanebjælke på telefonen, Mere-menu som fliser og indstillinger som fliser.
- **Økonomi:** ugen som et ur (tryk på en dag for dens varegrupper og beløb), jeres rytme, forbrug og besparelse som ét stort ur over uger, måneder og år, samt bonen for hver REMA-kvittering.
- **Madplan:** træk og slip med et tydeligt håndtag, og retten kan også flyttes fra dagens menu.
- **Indkøb:** tilbud øverst, hvad kurven koster i Nemlig.com og Bilka ToGo, og varer kan lægges i deres kurv. REMA er madplanens butik, og Middagsro bestiller aldrig.
- **Varer og Sundhed:** top 20 med billeder og prisspænd, og kurvens tallerken.
- **Udseende:** Frisk er det nye designs eget udseende; Hverdag og Theme Studio bruger det med deres egne farver.

### Changed
- "Fjern købte varer" fjerner kun de afkrydsede varer fra REMA-listen.
- Kvitteringslinjer regnes som pris × antal, og ugerne går fra søndag til lørdag i dansk tid.
- Et tryk på den aktive fane ruller til toppen, og sider åbner fra toppen.

### Fixed
- Profilmenuen skæres ikke længere af bag siden.

## [3.0.0b4] - 2026-11-19

### Fixed
- Profilmenuen (tryk på profilknappen) blev skåret af nederst bag siden, når toppen var lav. Nu ligger den altid over siden og lukker, når man ruller eller trykker et andet sted.
- Udseende i mørk tilstand: farveprøverne viser de mørke farver, så ingen af dem forsvinder mod baggrunden.

### Notes
- Beta.

## [3.0.0b3] - 2026-11-19

### Added
- **Træk og slip i madplanen.** Hver ret har et tydeligt håndtag til venstre: træk retten til en anden dag, så rykker de andre retter med. En stiplet boks over dagene fortæller, at man kan. Retten kan stadig også flyttes fra dagens menu.

### Changed
- Tryk igen på den fane, du står på, så rulles der op til toppen.
- En side åbner altid fra toppen.
- Historik › Indkøb: hver kvittering har kvitteringsikonet i venstre side, tidspunkt, antal linjer, hvad der blev sparet og varegrupperne – og åbner bonen ved tryk.
- **Udseende.** Frisk er nu præcis prototypens udseende: blå (#1664FF), lyse blågrå flader, Inter og runde kort med blød skygge – også i mørk tilstand. Hverdag og Theme Studio bruger det nye design med deres egne farver. Udseende vælges med tre kort med farveprøver.

### Notes
- Beta.

## [3.0.0b2] - 2026-11-19

### Changed
- **Hele panelet har nu prototypens design 1:1.** Madplan med uge-faner, ugens dage som tallerkener (👍 👎 ♥ ⋯), stort beløb og knapper, "Ny madplan"-kortet med Første dag, Ønsker, Tilpas dagene og Overrask os, og Månedens frysermad. Opskrifter åbner på samlingen som kort med tegnede retter. Indkøb med "Ugens tilbud i jeres butikker", billigere varer fra listen og en ren indkøbsliste. Favoritter som produktkort med tilbudsmærke og klokke. Spisekammer, Historik og Indstillinger (fliser) i samme stil.
- **"Mere" er et ark med fliser** nederst på telefonen, og fanen viser navnet på den side, du er på. Fanerne har prototypens ikoner.
- Madplanen og forsidens uge starter med dagen i dag; de tidligere dage i ugen ligger foldet under "Tidligere i ugen".
- Økonomi: trykker du på en dag i ugeuret, viser varegrupperne og beløbene nu den dags køb.
- "Tøm kurv" er blevet til **"Fjern købte varer"**: kun de varer, der er krydset af på REMA-listen, fjernes – resten bliver stående.
- "Vi handler i" (skift butik) er flyttet fra toppen af hver side til Indstillinger › Butik.
- En ret flyttes nu en dag op eller ned fra dagens menu.

### Notes
- Beta.

## [3.0.0b1] - 2026-11-19

### Added
- **Ny forside med "Jeres rytme".** Panelet åbner nu på en forside med en levende gade i toppen: himlen følger klokken, køkkenet damper, og butikken viser ÅBENT/LUKKET. Her er ugens madbudget med ring, dagene og et felt til at kontere et beløb (+100/+250/+500), ugens aftensmad som tallerkener (Denne uge / Næste uge – tryk på en dag for opskrift, skift og rester) og et lyn-søgefelt, der sætter varer på REMA-listen.
- **Header på alle sider** med Middagsro-logoet og profilknappen; stor på forsiden og en lavere udgave på de andre sider. På telefonen ligger fanerne i en svævende bundbjælke (Forside, Madplan, Indkøb, Økonomi, Mere), og popups åbner som ark nedefra.
- **Økonomi tegnet om:** ugen som et ur (søndag øverst, dagene stablet i varegruppernes farver, NU-viseren og stiplet "plejer"), kontér et beløb direkte, tryk på en dag for dens køb og på en REMA-kvittering for at se bonen. "Jeres rytme" viser jeres store handelsdag, og Forbrug & besparelse er ét stort ur: et år i uger, et år i måneder eller fem år, med varegrupper, sparet på tilbud, snit og budget – tryk eller træk for at gå i tiden. Nederst: sparet i alt, brugt i REMA i alt og 5 års udvikling. Måned, uger, år og køb ligger stadig nedenunder.
- **Varer:** jeres top 20 med REMA's egne billeder og prisspænd pr. stk.
- **Sundhed:** "Kurvens tallerken" – hvad kvitteringerne siger, I faktisk købte de seneste 8 uger – og grønt mod søde sager måned for måned.
- **Indkøb: hvad koster kurven andre steder?** Er Nemlig.com eller Bilka ToGo tilføjet som butik ved siden af REMA, søges ugens liste dér med jeres egne priser og vises med levering og pakkegebyrer, og varerne kan lægges i den butiks kurv. REMA bliver madplanens butik; Middagsro bestiller aldrig.
- Madplanens retter er tegnet som tallerkener, og "Hold skærmen tændt" er nu en kontakt.

### Changed
- "Tilbud og priser" er flyttet fra Madplan til toppen af Indkøb, og konteringen er flyttet fra Madplan til forsiden og Økonomi.
- Kvitteringernes varelinjer regnes nu rigtigt: REMA's pris er for ét stk., så en linje koster pris × antal (Varer, kvitteringer og forbrug).
- Ugerne i forbruget går fra søndag til lørdag i dansk tid, og alle 52 uger vises.

### Notes
- Beta.

## [2.22.1b1] - 2026-11-19

### Changed
- **Ugebudget nulstilles hver uge.** Med et budget pr. uge starter den nye uge nu altid forfra på ugebeløbet (på jeres valgte ugedag – søndag). Ubrugt beløb bæres ikke længere videre, og en uges overforbrug trækkes ikke fra den næste. Et budget pr. måned bærer stadig ugens rest videre inden for måneden som før.

## [2.22.0b1] - 2026-11-19

### Added
- **Flere REMA 1000-konti til kvitteringer (op til 5 i alt).** Under Økonomi-indstillinger kan du nu tilføje husstandens andre REMA-logins (op til 4 ekstra). Deres kvitteringer hentes også og konteres i budgettet, så alle jeres REMA-køb – uanset hvem der betaler – tæller med i Økonomi, varestatistikken og forbrugs-overblikket. Loginnene bruges **kun** til kvitteringer; de rører ikke indkøbslister, favoritter eller madplaner. Fjerner du en konto igen, fjernes dens kvitteringer og det, de har konteret, også.

### Notes
- Ekstra logins valideres ved tilføjelse (forkert adgangskode afvises). Hver kontos kvitteringer flettes på tværs, så intet tælles dobbelt.
- Beta.

## [2.21.0b1] - 2026-11-19

### Added
- **Økonomi-overblik over REMA-forbrug.** Nederst på Økonomi-siden vises nu et grafisk, interaktivt overblik bygget direkte fra kvitteringerne: skift mellem **Uge / Måned / År**, med **højeste** og **laveste** forbrug, **gennemsnit** pr. periode og **sparet på tilbud** i alt. Animerede søjler med detaljer ved berøring. Kun REMA 1000-kvitteringer, så intet tælles dobbelt med de øvrige bogførte køb.
- **Hele REMA-historikken konteres i budgettet.** Slår du automatisk kontering til, bogføres nu hele din kvitteringshistorik (ikke kun fra i dag), så månederne bagud fyldes med reelt REMA-forbrug. Dedupet, så intet bogføres to gange.

### Notes
- Apple Pay-genvejen (`middagsro.register_purchase`) er uændret og bruges fortsat til køb uden for REMA.
- Beta.

## [2.20.0b2] - 2026-11-19

### Fixed
- **Kvitteringslisten:** butiksnavnet vises nu som "REMA 1000 Kolding" i stedet for den dobbelte "Kolding · Kolding".
- **Kvitteringsvisning:** betalingslinjen viser korttype når den kendes, ellers "BETALT" (ikke en rå kode).

## [2.20.0b1] - 2026-11-19

### Added
- **Historik har nu tre faner: Indkøb, Madplaner og Varer** (kun REMA 1000).
  - **Indkøb** viser dine kvitteringer. Tryk på en, og den vises som i REMA 1000-appen – butik, dato, varelinjer (med "2 á 2,95" og "Rabat per stk."), Total, Heraf moms, Bruttosubtotal, Rabat total og Bon ID.
  - **Varer** samler alle købte varer på tværs af kvitteringer: antal købt i alt, hvor mange gange, laveste/højeste pris og seneste pris. Varer købt mere end 5 gange markeres med ★. Søgefelt og nøgletal øverst.
- **Hele kvitteringshistorikken hentes og gemmes.** Kvitteringer trækkes inkrementelt (kun nye siden sidst) og gemmes lokalt, så varestatistik og Økonomi har alle køb – også efter genstart eller hvis Scan Selv-backend er nede.
- **Nye sensorer for seneste køb:** *Seneste køb* (betalt pris, dvs. med rabat) og *Seneste køb uden rabat* (bruttosubtotal), begge med dato, butik, antal varer og rabat som attributter. *Seneste kvittering* (dato) viser nu også brutto og rabat.
- **Kontér kvitteringer automatisk i Økonomi.** En ny indstilling under Madbudget bogfører hver REMA 1000-kvittering som et køb, så Apple Pay-genvejen kan droppes. Kun kvitteringer fra den dag, du slår det til, konteres – den hidtidige historik røres ikke. Idempotent, så intet dobbeltbogføres.

### Fixed
- **Butiksadresse på kvitteringer.** Adressen læses nu fra det indlejrede `address`-objekt, så postnr., by og vej udfyldes korrekt i stedet for en rå tekstklump.

### Notes
- Beta. Nye websocket-kommando `middagsro/receipt` (henter én fuld kvittering på forespørgsel) og felt `receipts` i panel-state.

## [2.19.2b1] - 2026-11-19

### Fixed
- **Receipts request headers.** Send the app's required headers on the Scan Selv calls — `X-App-DeviceId` (a per-install id, which was missing), `X-App-Platform: Android`, `X-App-Version`, `X-App-Language` and a matching User-Agent — so the backend no longer answers 400 "Malformed request". (Beta.)

## [2.19.1] - 2026-11-19

### Fixed
- **Receipts request:** always send the required `since` filter (ISO-8601 with ms, defaulting to far back for all receipts) and use the app's own request headers, so the backend no longer answers 400 "Malformed request". The Scan Selv token itself is accepted.

## [2.19.0] - 2026-11-19

### Added
- **Digital receipts now work.** Middagsro signs in to REMA's Scan Selv backend with the account's own OAuth2/PKCE flow (client `scan-and-pay`), using the same e-mail and password, and reads `user/receipts` with that token. The **Seneste kvittering** sensor and the **`middagsro.get_receipts`** action are now live for REMA 1000 accounts. Reverse-engineered and verified live against a real account.

## [2.18.7] - 2026-11-19

### Changed
- **Receipts endpoint confirmed, auth pending.** Live testing pinned the receipts endpoint to the Scan Selv gateway `GET /v1/user/receipts`. It validates a Scan Selv-audience token and rejects the shared web token ("Invalid token"), so receipts need the Scan Selv app's own sign-in, which is not implemented yet. The client now targets that endpoint and fails soft with a clear message; the sensor stays empty. Docs updated to mark receipts as in progress.

## [2.18.6] - 2026-11-19

### Fixed
- **Receipts are a POST to `/api/v1/user/receipts`:** the account API answered REMA's own "Method not allowed" (405) to GET on this path, so it is a POST. The Scan Selv gateway rejected the shared token ("Invalid token"), so the account API host is used.

## [2.18.5] - 2026-11-19

### Changed
- **Receipts endpoint probing (diagnostic):** narrowed to `/v1/` paths, added the Scan Selv app headers, and captured response bodies to pin down the live endpoint.

## [2.18.4] - 2026-11-19

### Changed
- **Receipts endpoint matrix:** both earlier guesses answered 404/405, so the client now probes a small matrix of method+host+path candidates and uses (and remembers) the first that answers, reporting each status when none do. Live endpoint still being pinned down.

## [2.18.3] - 2026-11-18

### Fixed
- **Receipts use POST, not GET:** the account receipts endpoint on `api.digital.rema1000.dk` answered 405 to GET; it is a POST (with an optional `sinceDate`). Narrowed the candidate list to the account API host.

## [2.18.2] - 2026-11-18

### Fixed
- **Receipts endpoint discovery:** the exact host/path for digital receipts isn't certain from the app, so the client now tries a small ordered list of candidate endpoints and uses (and remembers) the first that answers, instead of a single hard-coded URL that returned 404.

## [2.18.1] - 2026-11-18

### Fixed
- **Receipts endpoint:** call the Scan Selv backend at its host root (`user/receipts`) instead of under an `/apps/scanselv/` prefix, which returned 404. Verified live against a real account.

## [2.18.0] - 2026-11-18

### Added
- **Digital receipts (kvitteringer)** from REMA 1000: a **Seneste kvittering** sensor with the newest purchase's date, total, store and line count, and an action **`middagsro.get_receipts`** (`limit`, `since`) that returns the receipts for automations and dashboards. Read from the REMA 1000 Scan Selv backend with the account you already log in with — only for REMA 1000 accounts, and never blocks setup if the backend is unavailable.

## [2.17.0] - 2026-11-17

### Added
- **The message centre** (Indstillinger › Beskeder): a card for offers on the watch list and one for the food budget, with a phone beside them. Each can be turned off, go through the quiet hours or be held back, and has its own icon and colour on the phone. After the quiet hours, what was held back comes as one message (*Mens du sov*) or nothing.
- **Udseende:** three looks shared with EV Planner and Hverdagsro – Theme Studio (your Home Assistant theme, as before), Frisk and Hverdag. Kept per person.
- **A profile menu** at the top right: Indstillinger, Beskeder and Udseende.

### Changed
- **The tabs look as in EV Planner** on a wide screen: an icon on each, the chosen one as a soft pill. Indstillinger is in the profile menu there; on a phone it is still under *Mere*. Madplan is still first.

## [2.16.0] - 2026-11-11

Everything from the betas 2.16.0b1 and 2.16.0b2 (the sections below), tested on a real household's automatic plan.

### Added
- **Madpakker** (#66): packed lunches per school day, days off from a calendar, weekly items bought *pr. madpakke*, and the AI's packed lunch suggestions from the week's offers and leftovers.
- **Weekly items by use** (#66): milk 5,5 l a week, and on the shopping list you write how much is left; weekly items in groups (*Morgenmad*, *Madpakker*, *Husholdning*).
- **Spisekammer with dates and places** (#66), *Læg overskud i spisekammeret* after shopping, and the action `middagsro.add_to_pantry`.

### Fixed
- **The plan has all the days chosen** (#72, PR #73 by @nagels): a plan for seven days no longer stops at the last day of the avis that is out – also for automatic plans made before next week's avis.

## [2.16.0b2] - 2026-11-08

### Fixed
- *Læg overskud i spisekammeret* names an item by the ingredient ("piskefløde"), not the product ("PISKEFLØDE 36%"), so the next plans' recipes find it.

## [2.16.0b1] - 2026-11-08

### Added
- **Madpakker** (#66): under *Indstillinger › Faste varer*, how many packed lunches a school day and on which weekdays, and a calendar whose all-day events are days off (efterårsferie, skolefri). A weekly item can be bought *pr. madpakke* (rugbrød 0,25 pk, pålæg 20 g), and items in the group *Madpakker* follow the week: none in a holiday week, fewer in a short school week. The plan shows the week's packed lunches, and the AI can suggest packed lunches from the week's offers and the dinners' leftovers.
- **Weekly items by use** (#66): a weekly item can be a use per week instead of a number of packages – milk 5,5 l a week – and on the shopping list you write how much is left; only the rest is bought (all of it left: not bought this week). Weekly items have groups – *Morgenmad*, *Madpakker*, *Husholdning* – shown as headings on the shopping list.
- **Spisekammer with dates and places** (#66): an item can have *Brug senest* and where it is (køleskab, fryser, skab). The plan uses what must be used first early in the week, and the date is marked when it is close or past.
- **Overskud i spisekammeret** (#66): after shopping, *Læg overskud i spisekammeret* puts what the packages hold beyond the dishes' needs (520 g of a 1 kg bag of rice) in the pantry, so the next plans use it.
- **Action `middagsro.add_to_pantry`** (#66): put something in the pantry from a voice command or an automation ("vi har 2 peberfrugter"), added to what is there.

### Fixed
- **The plan has all the days chosen** (#72, PR #73 by @nagels): a plan for seven days stopped at the last day of the avis that was out – five dinners when the avis ended on thursday. The avis only has to cover the shopping day; the whole period is planned with the prices and offers known then, both for plans made by hand and automatic ones, and the day picker shows every day.

## [2.15.0] - 2026-11-08

Everything from the betas 2.15.0b1 to 2.15.0b7 (the sections below), tested on a real household's plans.

### Added
- **Nemlig.com as your shop** (#67): offers, your Nemlig prices and products, and the shopping list sent to your basket on nemlig.com. Login goes through Nemlig's Queue-it waiting room the way a browser does; a real queue is shown as its own message. Middagsro never chooses a delivery time and never orders.
- **Change any day of the plan as freely as in Ny madplan:** a day's menu asks what the day is – *Ret*, *Restedag*, *Ingen madlavning* or *Spring over*. A dish can be an AI suggestion (optionally vegetarian), from the collection, REMA's recipes or Mealie, or written yourself – with *Køb ind til retten* (#70).
- **The quick + REMA-listen buttons can go to another to-do list** (#45).
- From PR #69 by @nagels: delete freezer plans, *Spisekammer* with shared ingredient quantities, switching shop from the panel, and customisable navigation and phone shortcuts.

### Changed
- **A leftovers day changes on its own:** a new dish on Thursday's leftovers day goes on Thursday, and Monday keeps its dish.
- **Skipped days stay in the plan**, grey and marked *Springes over*, and can be changed back.

### Fixed
- **The shopping list follows the plan when days are changed by hand:** items no dinner uses leave the list, items named differently are matched to their line, missing items are added, and amounts follow the recipes – down as well as up, unless you set the amount yourself or it can't be counted.
- Items bought in another chain are counted in that chain's package; baking potatoes and chicken breasts weigh what they do.
- Turning the phone sideways and back no longer leaves the panel zoomed in with large text.
- The REMA and Mealie pickers in a day's menu, the day menu's choices on a phone, and *Gør til restedag*.

## [2.15.0b7] - 2026-11-08

### Fixed
- An amount the shopping list can't count in the package's unit ("7 stk" chicken breasts against packages sold by weight) no longer makes the list buy less: the amount is only lowered when every dish's amount could be counted.
- Chicken breasts weigh about 150 g each, so "7 stk kyllingebryst" is counted as about 1 kg.

## [2.15.0b6] - 2026-11-08

### Fixed
- **The shopping list follows the plan when days are changed by hand:** after a new dish, a leftovers day, a skipped day or a day without cooking, items no dinner uses any more leave the list (not your weekly items, items you added, or items already sent), an item a dish names by another name is matched to its line ("KYLLINGEBRYSTFILET 450 GR." is the chicken already on the list), an item the AI named but left off is added, and the amounts follow the recipes – down as well as up, unless you set the amount yourself.
- An item bought in another chain is counted in that chain's package: 1.5 kg potatoes is one 5 kg bag from Bilka, not three.
- Bagekartofler weigh as baking potatoes (about 250 g each), not as small potatoes.
- Turning the phone sideways and back no longer leaves the panel zoomed in with large text that can't be used: the text keeps its size in landscape, and a zoom the phone made itself is undone.

## [2.15.0b5] - 2026-11-08

### Changed
- **Skipped days stay in the plan**, grey and marked *Springes over* – also the days skipped under *Tilpas dagene* when the plan was made. Tap one to take it back as it was, or to make it a dinner, a leftovers day or a day without cooking right away.

### Fixed
- *Gør til restedag* did nothing until another day was chosen in the list: the nearest earlier dinner is now chosen from the start.

## [2.15.0b4] - 2026-11-08

### Fixed
- Choosing a dish from REMA's recipes or Mealie (in a day's menu and in *Tilpas dagene*) found nothing: the list was never loaded.
- The day menu's four choices no longer lie on top of each other on a phone: two by two, with room for *Ingen madlavning*.

## [2.15.0b3] - 2026-11-08

### Added
- **Change any day of the plan as freely as in Ny madplan:** a day's menu now asks what the day is – *Ret*, *Restedag*, *Ingen madlavning* or *Spring over* – like *Tilpas dagene* does before the plan is made. *Ret*: three AI suggestions (optionally only vegetarian), a dish from the collection, REMA's recipes or Mealie, or one you write yourself. *Restedag*: choose which earlier day's dinner the day eats – that dinner is cooked in a double portion, its recipe and the shopping list follow, and the day's own dish and items leave the list. *Ingen madlavning*: Spiser ude, Take-away, Rugbrødsdag or your own text.

### Changed
- **A leftovers day changes on its own:** choosing a new dish for, say, Thursday's leftovers of Monday puts the dish on Thursday – Monday keeps its dish and cooks one portion. Changing Monday's dish from Thursday is still possible (*Skift … i stedet*), and the leftovers follow it. A leftovers day that is skipped or given a text lets go of its food day too.

### Fixed
- **Nemlig.com login through the waiting room** (#67): Nemlig.com sends every new session to its Queue-it waiting room, which normally sends it straight back with a token the site exchanges for an accept cookie. Middagsro gave up at the first redirect ("Nemlig.com har kø lige nu") every time; it now follows the waiting room the way a browser does – only between nemlig.com and queue-it.net – keeps the cookie exactly as the site set it, and goes through again if a later call is sent there. Only a real queue (or a check that needs a browser) stops the login.
- A Nemlig.com queue is shown as its own message in the login form instead of the generic "Kunne ikke få forbindelse".

## [2.15.0b2] - 2026-11-04

### Added
- **Nemlig.com as your shop** (#67): choose *Nemlig.com* when adding Middagsro (or under *Omkonfigurér*) and log in with the Nemlig account. The week's offers are Nemlig's offer page (Ugens Priskup, Skarp pris, Dagstilbud …, mix offers as "3 for 48 kr."), every item gets your Nemlig price and product, and the shopping list is sent to your basket on nemlig.com – absolute quantities, confirmed against the basket, never sent twice. Middagsro never chooses a delivery time and never orders. The password is kept in Home Assistant and sent only to nemlig.com.

## [2.15.0b1] - 2026-11-04

### Added
- **Køb ind til en ret, du selv skriver** (#70): in a day's menu, *Skriv selv* has *Køb ind til retten* – the AI writes the dish's items on the shopping list and makes the recipe, as *Skift ret* does – next to *Ingen madlavning* (Spiser ude, take-away), which buys nothing.
- **The quick + REMA-listen buttons can go to another to-do list** (#45): under *Indstillinger › Butik*, choose the to-do list that *Tilbud og priser* and the search's avis offers put things on (Bring!, Home Assistant's shopping list …). The meal plan's list is still sent to the REMA app.
- From PR #69 by @nagels:
  - Delete freezer plans from their overview or the open plan, with confirmation. Cart contents and ingredient inventory are retained.
  - **Spisekammer:** shared ingredient quantities for weekly and freezer plans. Shopping shows omitted amounts; usage is confirmed per dish and deducted once. Freezer portion changes recalculate shopping before cooking or cart transfer.
  - Switch installed shops from the panel, carry the current plan or start a new one, and optionally remember the choice. Carried plans get the destination shop's products/prices while retaining sent-item flags.
  - Customize desktop navigation and the four phone shortcuts, including their order. Preferences are saved per browser; remaining pages stay available under **Mere**.

### Fixed
- Budget booking uses labelled, equally sized amount/date inputs and a separate submit row on narrow cards.

## [2.14.0] - 2026-11-04

Everything from the betas 2.12.0b1 to 2.14.0b9 (the sections below), tested on a real household's plans.

### Added
- **The plan is built on recipes:** the AI chooses the week's dinners among the ready recipes that use the avis – yours and all of REMA's dinner recipes, kept in Home Assistant – and the shopping list is worked out from the recipes' linked products. At most two new dishes, approved before the list is sent.
- **Ugens tilbudsretter:** the week's cheapest dinners from the avis, priced per person, with what they save and which offers they use.
- **Recipes linked to REMA's products once** (*Find varer*, *Klar*, *Mangler N varer*, *Altid præcis denne*), and readiness counted with your basic items.
- **What each day is, as a dropdown** in *Tilpas dagene* and *Faste dage*: AI vælger, Vælg selv ret, Spring over, Restedag, Rugbrødsdag, Vegetardag or Fast ret. *Skriv på dagen* for a day without dinner, and skipped days can be taken back.
- **Favourites and dislikes are the recipes'** (♥ with how often, 👎 never chosen); the old lists are moved into the collection by themselves.
- **Usikre varer – a check before the list is sent**, with Middagsro remembering your choices, *Har det* and *Forkert vare*, an ingredient catalogue, REMA's shelf deciding what a product is, allergies checked, and Bilka for what REMA isn't sure of.
- **The food budget per week or per month**, and purchases that can be changed or deleted.

### Changed
- Matching of ingredients to products rebuilt and measured (`amounts.py`, `matching.py`, `matcher.py`, a shared product table), amounts counted in base units, one line per thing.

### Fixed
- Items from a removed dish are taken off REMA's list again; the old-plan banner after deleting a newer plan; plans for next week made from an avis without offers; and the many product errors listed in the betas.

## [2.14.0b9] - 2026-11-02

### Fixed
- **Røget laks became a salmon fillet on offer, "Hakkebøf med bacon" bacon:** an item made from a thing (smoked, pulled …) or made with something ("… med bacon") is never swapped for an offer.

## [2.14.0b8] - 2026-11-02

### Fixed
- **REMA recipes that were Klar lost it in 2.14.0b7:** an item REMA leaves off the shopping list (water, and the like) has no product, and was counted as missing. A recipe REMA has with every product is ready, unless you changed its products yourselves.

## [2.14.0b7] - 2026-11-02

### Added
- **What each day is, as a dropdown:** in *Tilpas dagene* each day is *AI vælger*, *Vælg selv ret* (with *Find ret i opskrifter*), *Spring over*, *Restedag*, *Rugbrødsdag*, *Vegetardag* or *Fast ret* (a dish you name). The days start as *Faste dage* in the settings have them, and are changed for that week only; *Opdater madplan* keeps the week's choices. *Faste dage* in the settings have the same choices. A rye bread day is on the plan with nothing made and nothing bought; a vegetarian day gets a vegetarian dinner. Fixed days saved before are read by their words (Rester: a leftovers day, Rugbrødsdag: rye bread, others: a fixed dish).
- **Favourites and dislikes are the recipes':** ♥ makes a recipe a favourite, and under it you choose how often it should be on the plan (every week, every 2nd week …); 👎 keeps it off. The lists *Familiens favoritter* and *Retter familien ikke kan lide* are gone from the settings: what was in them is in the recipe collection, as ♥ and 👎 recipes (a favourite with a name only is a wish to the AI until it has ingredients). A 👎 recipe can't be chosen for a day.
- **Gem on one of REMA's recipes:** the products you choose for its items are kept on REMA's recipe, without putting it in the collection; *Gem i samlingen* saves it in both places.

### Changed
- **Klar is by your pantry:** a REMA recipe whose item without a product is one of your basic items (risvineddike when eddike is in the house) is ready.
- The plan's buttons are tidied: the list is sent with the one wide button, *Se indkøbsliste* and *Start madlavning* below it, the help (?) by the title and the requirement checklist under the days. *Det skal AI'en huske* is only in the settings.
- The Opskrifter menu scrolls instead of crowding, and the REMA search has room above the categories. *Overrask os* asks first.

## [2.14.0b6] - 2026-11-01

### Added
- **The plan is built on recipes (*Byg madplanen på opskrifter*, on by default):** the AI chooses the week's dinners among the ready recipes that use the avis (yours and REMA's, priced as on *Tilbudsretter*), and the shopping list is worked out from the recipes' linked products in amounts for your household, not written by the AI. An item that may be another of its kind takes the week's cheaper offer of that kind ("Avisvare: … – i stedet for …" on the list). A REMA recipe the plan uses goes in your collection. With too few ready recipes for the days to cook, or the setting off, the plan is made as before.
- **At most two new dishes, approved before the list is sent:** a dish that is none of the recipes is marked *Ny ret – godkend*. *Godkend retten* in the day's menu puts it in the collection (its items linked to the products the plan found) and lets the list be sent; *Skift ret* replaces it. An automatic send waits for the approval.

### Fixed
- Vegetarian items (vegetariske pølser) are never swapped for an offer of the meat kind.

## [2.14.0b5] - 2026-11-01

### Fixed
- **Tilbudsretter compared packages of different sizes:** an offer now takes an item's place at its price for as much as the item's product holds (450 g of chicken breast on offer against a 600 g package), and only when the sizes can be compared (a 10-pack of eggs is not a 30-pack).
- **"Tuborg Squash" stood in for squash:** drinks (sold with a deposit, cola, juice …) are not offers for a dinner.
- **Lunch and snacks among the dinners:** REMA's recipes for lunch, the lunch box, starters, side dishes and the like are left out, unless REMA has them as dinners too.

## [2.14.0b4] - 2026-11-01

### Added
- **Ugens tilbudsretter:** a new page under Opskrifter with the week's cheapest dinners from the avis. Every ready recipe, yours and REMA's, is priced at the plan's first day: an item whose product is on offer counts at the offer's price, and an item not marked *Altid præcis denne* takes an offer of the same kind when it is cheaper (minced beef, chicken breast, salmon, pasta, potatoes, cream …). Each dish shows its price per person, what it saves and which offers it uses; sort by *Billigst pr. person* or *Mest sparet*. Your rules leave dishes out (allergies and what you avoid, dishes you don't like, dishes from the last weeks), and the page says how many. The price is an estimate with one package of each item.
- An offer only stands in for things sold as themselves: not *brunede kartofler* for potatoes, nor *tun i tomat* for tomatoes.

## [2.14.0b3] - 2026-11-01

### Added
- **A recipe's items linked to REMA's products, once:** a recipe shows how many of its items still need a REMA product. *Find varer* suggests one for each (your earlier choices and the shared table first, then a search), with *Brug* for each suggestion, a few others to choose from, and *Brug de sikre forslag* for all the sure ones at once. *Har vi altid* marks an item you don't buy. A recipe not in the collection yet (a link, a scan, a recipe site or one of REMA's) gets the suggestions as soon as it opens. Nothing is saved until the recipe is.
- **Kinds and exact products:** each item shows its kind (*pasta*, *hakket oksekød*). *Altid præcis denne* marks an item that must be that very product (fettuccine spinat); by default another product of the same kind may be used when it is on offer (the planner uses this in a later beta).
- **"Klar" and "Mangler N varer" in the collection**, and a filter *Mangler varer* for the recipes to link. A recipe's linked products are what its days put on the shopping list.

## [2.14.0b2] - 2026-11-01

### Added
- **Change or delete a purchase:** tap a purchase under *Økonomi › Køb* to change its amount, day, shop or note, or to delete it. Right after booking, the message has a *Fortryd* button, and the budget card on the plan has a link to the purchases.
- **The food budget a week or a month:** choose whether you enter it per week or per month. A weekly amount is the same every day (1.400 kr. a week is 200 kr. a day), and the month is what its days add up to; the week and month views use the same budget either way.
- **Take a skipped day back:** the days under *Springes over* can be tapped to bring the day back, with its dish, its items and its leftovers days as they were. A day skipped before this version comes back empty, for a new dish.
- **Write a day yourself:** *Skriv på dagen* in a day's menu (Spiser ude, Skolefest …). There is no dinner to make that day, so the dish's own items leave the list; *Opdater madplan* keeps the day as you wrote it.

### Fixed
- **Items from a removed dish stayed on REMA's list:** when a sent item leaves the plan (a day deleted, skipped or written by hand, another dish chosen, *Har det*, *Forkert vare* or a deleted item), the amount sent is taken off REMA's list again, and the line is removed when nothing is left. A line ticked off in the app, or more of it you added yourselves, is left as it is.
- **"Du ser en ældre madplan" on the newest plan:** after deleting a newer plan in the history, the plan you were looking at is the newest, and the banner is gone (also when the plan looked at was itself deleted).

## [2.14.0b1] - 2026-11-01

### Added
- **All of REMA's dinner recipes, kept in Home Assistant:** a few minutes after start Middagsro reads every recipe in REMA's dinner categories (Aftensmad, Nem hverdagsmad, Mad for børn, Kødfri, Fisk & skaldyr) with the product each ingredient is linked to and its prices. It reads one page (20 recipes) a minute, so REMA is never pressed, and reads them again once a week. The recipes are kept on your Home Assistant only, not in the repository.
- **"Klar" on a recipe card:** every item of the recipe that is bought is linked to one of REMA's products, so a plan can use it without anyone checking its items. The REMA recipes page says how many recipes are read and how many are ready.
- Once every recipe is read, the popular recipes, the categories and the search on the REMA recipes page are answered from Home Assistant (faster, and search also finds words in the ingredients); *Nyeste* and the other categories still ask REMA.

## [2.13.0b6] - 2026-11-01

### Fixed
- **"Klassisk dansk gullasch" of hakket oksekød (meatballs in paprika sauce):** the AI is told that gullasch, stroganoff, boeuf bourguignon and other stews are made of meat in pieces, also when minced beef is on offer; a plan that still has one of them with minced meat is sent back to the AI, and a day it keeps is swapped by Middagsro. A recipe whose meat doesn't fit its dish is written as the dish the meat is for, not an imitation.

## [2.13.0b5] - 2026-11-01

### Fixed
- **"Schulstad brød" marked Tjek:** the words of an item's name are also looked for on the package's underline, where REMA writes the brand ("600 GR. / SCHULSTAD").

## [2.13.0b4] - 2026-11-01

### Fixed
- **"Fettuccine spinat pasta" became PASTA SKRUER, marked sure:** the words of an item's own name that say which one of a thing it is (*fettuccine* and *spinat* pasta, *rød* peberfrugt) must be in the product's name. A product that has them beats a cheaper one that doesn't, also in a smaller package; when the shop has none, the item is marked *Tjek*.
- **Your choice for one pasta was the choice for every pasta:** a product you keep, choose or leave out is remembered for what the item is called (fettuccine spinat pasta), not only for the ingredient (pasta), so the bolognese keeps its spaghetti. (Choices remembered before are still used for items without such words.)
- **A dish from the last weeks is swapped by Middagsro itself** when the AI keeps suggesting it: the day is changed as *Skift ret* does it, to the first suggestion that is no repeat. The AI is also told which main to leave out ("uden laks"). Only a day that can't be swapped keeps its warning.
- **Chicken with potatoes is not the same dinner every time:** a common main (kylling, svinekød, hakket oksekød …) only makes two dinners the same when the sides are too.

## [2.13.0b3] - 2026-11-01

### Fixed
- **A plan for next week made from the wrong avis:** REMA's "Meget Mere REMA 1000" (4 to 25 November, no offers) was taken for next week's avis, so *Lav madplan automatisk* made a plan for week 46 without any offers on 1 November. An avis without offers, or one that runs for more than ten days, is never a week's avis: it neither starts an automatic plan nor moves the start of the next plan.
- **"Kunne ikke lave madplanen: 'id'":** a new plan with an uncertain item, and an AI to help choose, stopped before it was saved. The plan's items get their ids before the AI is asked (and the panel's buttons work on a new plan without a restart).

## [2.13.0b2] - 2026-10-31

### Added
- **Har det** for an item you have at home: it is taken off the list this time, and Middagsro learns nothing from it – next time it is on the list again. It is in the list of uncertain items and on every item's own page (*Har det hjemme*).

### Changed
- **Udelad is now Forkert vare**, so it says what it does: the item is left out, and that product is never taken for the ingredient again. *Har det* after *Forkert vare*, or *Tag den med igen*, takes that back.
- *Gem som testsag* only includes items left out as the wrong product, not the ones you have at home.

### Fixed
- **"Barbecue Sauce Original" found nothing:** BBQ is read as barbecue, and words like *Original* and *Classic* no longer decide what a thing is. Plain kyllingebryst is still never the BBQ one.

## [2.13.0b1] - 2026-10-30

Beta: a new core for finding products – measured, shared and in its own modules.

### Added
- **Gem som testsag** under *Indkøb → Flere muligheder*: downloads the plan's items you kept or chose (and the ones you left out), with everything REMA answered, as a file for the tests (`tests/corpus/cases/`). The tests match them again by name and report how many get the right product. Only ingredient names and product numbers are in it.
- **Measured matching:** every test run counts the right products, the *sure but wrong* ones (bought without asking – must be 0), the unsure and wrong, the not found and the wrong counts, with the shared table and by name alone; the numbers are on the CI run's page.
- **A shared product table** (`data/links.json`): ingredient names and the REMA products they are, seeded from the test corpus. A name in it gets its product straight away (after your own choice and the offers), still by your organic and egg rules; a product you said no to is never taken.
- **Del jeres valg** opens GitHub with your chosen products (ingredient and product number, nothing about you) as an issue, so they can go into the shared table for everyone.
- **The AI names the catalogue entry:** each shopping item may come with a key from the ingredient catalogue. For words the catalogue doesn't know ("vårløg") the key decides what is searched for, and the item is marked *Tjek* unless its words say the same.

### Changed
- **Amounts in base units:** an item written as "300 g" in one recipe and "1 pk" in another keeps both, and the packages are counted from both (two packs, not one). Grams of something sold per piece are counted in pieces (600 g squash: two).
- **Another shop for what REMA isn't sure of** is now a step of its own that can take more shops than Bilka (`shops.py`).
- The matching moved out of `mealplan.py` into `amounts.py`, `matching.py` and `matcher.py`.

## [2.12.0b3] - 2026-10-30

### Added
- **Find varer igen** under *Indkøb → Flere muligheder*: every item of the plan that isn't sent is read again from its words and matched with the rules as they are now – same dishes, one line per thing, and what isn't sure is looked for in Bilka. What you chose, kept, left out or moved to another shop stays as it is. So a plan made with an older version gets the newest fixes without making a new plan.

## [2.12.0b2] - 2026-10-30

Beta: fixes from a real week-45 plan made with 2.12.0b1.

### Added
- **Bilka for what REMA has no sure product for:** with Bilka among *Andre butikker*, a line Middagsro isn't sure of in REMA (galangarod, romainesalat …) is looked for in Bilka ToGo by the same rules. A sure match goes on Bilka's list under Indkøb at Bilka's price (and can be moved back); a line Bilka isn't sure of either stays among *Usikre varer*.

### Fixed
- **Behold, Udelad, Behold alle and Glem valget did nothing but show an error:** the panel's command for them was never registered in Home Assistant ("Unknown command").
- **Æg in the Thursday basket without being on offer:** a dish built on Thursday's skrabeæg offer, with the family's organic eggs chosen, put the eggs in the Thursday basket at the normal price. Only the offer's own product waits for its day; the rest is bought and priced on the shopping day.
- **A colour or sort the line names is kept:** "rød peberfrugt" is never GUL/ORANGE PEBER and "romainesalat" never icebergsalat or hjertesalat; a product that doesn't say it is the red one (ØKO. PEBER) is marked for a check.
- **An offer's product must be what the line is called:** "Mini-baguettes" searched as "brød" no longer gets the Schulstad offer's sødmælksbrød (baguettes and flutes are their own thing in the catalogue).
- **"8 pølser" of an avis pack** were 8 packs; they are counted by what a sausage weighs. "Rød peber" and "rød peberfrugt" are one line.
- **A recipe's instructions are not the name:** "Kaffirblade, fjern stilken i midten og striml bladene fint" is searched as kaffirblade.

## [2.12.0b1] - 2026-10-30

Beta: the matching of ingredients to REMA's products rebuilt. Please check the shopping list of a new plan closely and report what is wrong.

### Added
- **Usikre varer – a check before the list is sent:** when Middagsro is not sure a product is the right one for an ingredient, the line is marked *Tjek* or *Usikker* on the shopping list, with the other products it could be. A yellow box at the top lists them: keep the product, choose another, search for one, or leave the line out. The new setting **Indstillinger → Indkøb → Usikre varer** decides what a send does with lines nobody has looked at: wait for the check (default – an automatic send at 02:00 goes without them), send them as chosen, or leave them out.
- **Middagsro remembers your choices:** a product you keep, choose or put on a line yourself is the one that ingredient gets in the next plans (marked *Jeres valg*); a product you leave out is never taken for that ingredient again. *Glem valget* on the line undoes it.
- **An ingredient catalogue:** some 250 common ingredients with how they are searched, what one piece weighs (so "2 løg" from a kilo bag is one bag, not two, and "3 fed hvidløg" one bulb), whether they are fresh, canned or dried, and the words that make a product something else ("skalotteløg" is not løg, "stødt chili" is not fresh chili, "indbagt laks" is not laks).
- **REMA's own shelf decides what a product is:** department and category gate every search result, so cup noodles can never be nudler, a can of pepper strips never a fresh peberfrugt, grill skewers never food – and a line only gets a ready meal, a snack or a drink when it asks for one (a Friday frysepizza).
- **Allergies and avoided foods are checked:** every dish of a plan, every AI recipe and every item a recipe adds are checked against word lists for what the family can't eat; the AI is asked to put a dish or recipe right, and an extra item with a conflict is never added. (Gluten and lactose are left to the product choice, which prefers GLUTENFRI and LAKTOSEFRI products.)
- **Structured answers from the AI:** AI Task is given the shape of the plan, the recipe and the product choice, so the answer is valid JSON with the right keys. After the list is priced, one question to the AI picks among the products found for the uncertain lines.
- A corpus of REMA's real search results (164 lines, among them every error of a real week-45 plan) guards the matching in the tests.

### Changed
- **One line per thing:** the plan's "Løg", "Løg, i både" and "Stort løg" become one line with the amounts added up; the same for a web recipe's second onion.
- **Recipe text is not shopping:** a heading ("Dej:", "Fyld:"), the tin ("Tærteform"), water and remarks ("Server med ris", "Kan erstattes med skyr") never reach the list; "Evt. chili" is chili.
- **The usual size, not the cheapest package:** "2 dåser kokosmælk" is two normal cans, not mini cans of light coconut milk; a "vej selv" loose item is not chosen over a bag; "kokosmælk light" is only chosen when asked for. A percent asked for is kept ("creme fraiche 18%" is not the 38%). Frozen meat, poultry or fish only when clearly cheaper than fresh.
- **The avis offers shown to the AI** are food for dinner the family can eat: no household goods, sweets or drinks, nothing they avoid or are allergic to. Vegan and vegetarian households get the rule spelled out. The AI's checklist is only for the family's own rules – the other rules are checked by Middagsro – and the corrections from a previous try come last in the instructions, where the model weighs them most.
- A plan is checked against the rules before its list is priced (a worse try costs no searches), REMA's answers are kept for the rounds of one generation, and if the AI fails on a later round the best try so far is the plan. The budget feedback separates the fixed weekly items the AI can't change.
- A fixed day at a restaurant is no longer a leftovers day.

### Fixed
- Many wrong products from a real plan: cupnudler for "oksekød i strimler", pepper strips in a can for peberfrugt, soybeans for soja, bearnaise for fishsauce, ground chili for fresh chili, skalotteløg for løg, a date bar for peanuts, onions bought three times, 3 forårsløg as 3 bunches, a tart scaled by four, 1 kg chicken breast counted as 2 pieces, mini cans of light coconut milk.
- A recipe link's redirects are followed one hop at a time, each address checked, so a page can't lead to the home network.

## [2.11.0] - 2026-10-29

### Added
- **A meal plan across the shops:** under *Andre butikker*, *Byg madplanen på tilbud fra alle de valgte butikker* gives the AI every chosen chain's offers (Netto, Lidl, føtex …) next to REMA's, to pick the week's best across them. An item built on another shop's offer goes on that shop's own list under Indkøb at the offer's price (and can be moved back to REMA); the rest is bought at REMA as before. Off by default: then the other shops are for comparison, as until now.

### Changed
- **Det skal AI'en huske is followed:** the family's standing rules come first in the instructions for the plan and for every recipe, before everything else, and the AI must answer for each rule in the plan's checklist (shown under *Krav-tjekliste*).
- **A fixed day is made as the family describes it:** "Spaghetti og kødsovs: en pakke spaghetti, kød, pastasovs og ost" gives a recipe with just that – no extra herbs, bouillon or tomato purée, and nothing is added to the shopping list for it.
- **Recipe notes are not shopping:** "Lime, saften herfra" is lime, "Citronsaft (friskpresset)" is a lemon, "Rød chili, hakket (mængde efter smag)" is red chili, "2 stængler citrongræs" is citrongræs, "Purløg (tørret eller frisk)" is purløg – so they are matched to REMA's products instead of being added as free text.
- **Cupnudler are not nudler:** instant noodle cups are the last choice for a dish's noodles.

## [2.10.1] - 2026-10-29

### Fixed
- **A REMA 1000 account without a shopping list** (a new account, or one whose list was never made in the app) could not be set up: "The account has no shopping lists", and Home Assistant kept retrying (#62). Middagsro now starts with an empty list and finds the list as soon as one is made in the REMA 1000 app; sending to the list until then says so in Danish.

## [2.10.0] - 2026-10-29

### Added
- **Opdater madplan:** when a setting the plan is made from changes after the plan was made (days, leftover days, fixed days, household, budget, what to avoid …), the plan shows *Opdater madplan*. It starts from the plan you have – same first day and skipped days – keeps as many dishes as possible on their days and changes only what the new settings need; the updated plan takes the old one's place. Not once the shopping list has been sent (then a new plan is the way). After saving such a setting, the panel says so.

### Changed
- **A fixed leftovers day counts as a leftover day:** with 2 leftover days and *Rester* fixed on Thursdays, the plan has Thursday and one more leftover day – not three. The AI is told so, and the plan's check counts it the same way (so a plan with Thursday as its only leftover day no longer fails "0 restedage"). A fixed leftovers day may also be on a day otherwise kept free of leftovers.
- **Ny madplan takes less room:** *Tilpas dagene* (skip a day or choose its dish) is folded away until you open it – it stays open while days are tailored – and *Månedens frysermad* is its own folded card below.

## [2.9.0] - 2026-10-29

Built on the work of @nagels in #59 – thank you.

### Added
- **BilkaToGo's cart:** log in to Bilka with the Salling Group account from the BilkaToGo app and choose a Bilka store; assortment and prices follow that store, and the meal plan's groceries are sent to the same cart as in the app (ordering and pickup time stay in BilkaToGo). Products without a sure match are not sent but listed apart, with *Søg manglende varer igen*. Transfers keep receipts, so a repeated tap or a retry after a timeout never adds an item twice. The cart is read once for a whole send, instead of several times for each item. **The login is optional:** with empty fields Bilka works as before (prices on every item, the list in Home Assistant).
- **The store in the BilkaToGo app:** Middagsro makes the chosen store the active pickup store in the app when Home Assistant starts and before it changes the cart, and the setup says so.
- **Portions:** normal, 25 % more, 50 % more or double under *Familie og portioner*, for new weekly plans.
- **Månedens frysermad:** a separate freezer plan with four or five dishes for one cooking day, with its own wishes (*Ønsker til fryserretterne*), portions chosen per dish and one combined shopping list. It doesn't change the week's plan.

### Changed
- **Tilbud og priser is first on the front page**, above the meal plan.
- **Settings regrouped:** *AI til madplanen* has its own section (right after *Ugens madplan*), the pantry items are under *Indkøb og basisvarer*, portions under *Familie og portioner*, and clearer names for several fields. *Gem ændringer* is only active when something has changed.
- **Ingredients become the right products:** chopped and peeled tomatoes ("hakkede/flåede tomater", "tomater, hakket") are always canned, never fresh; home preparation is left out of searches ("finthakket løg" → løg, "presset hvidløg" → hvidløg); fresh or dried herbs as the recipe says; stock is bought as bouillon cubes (and bouillon is no longer in the default pantry); karrypulver, svinemørbrad and oksekød til gryderet find the right product. Recipe water is not on the shopping list.
- A recipe is scaled to at most 4 times its servings (more only with bigger portions), so a misread serving count can't multiply the shopping.
- The panel's files get a new cache revision when they change, so a browser never keeps an old panel.

### Fixed
- A freezer plan that can't be made is logged, and the panel says why in Danish.

## [2.8.1] - 2026-10-28

### Fixed
- **An AI service's error in plain Danish:** when the AI can't answer, the panel showed the service's raw error (e.g. Google's "402 … prepayment credits are depleted"). It now says what is wrong and what to do: the account has run out of credit, the service is too busy right now, or it refused the key – for the meal plan, recipes, other dishes and scanning. The log gets a short warning instead of a traceback.

## [2.8.0] - 2026-10-25

### Added
- **Bilka's prices on every item, not only its offers.** With Bilka among *Indstillinger → Andre butikker*, the shopping list says when an item is cheaper in Bilka at its everyday price, and *Tilbud og priser* shows Bilka's products next to REMA's. The prices are Bilka ToGo's (the webshop's, close to a Bilka shop's).
- **Bilka as the shop with prices:** chosen in the setup (or under Reconfigure), every item is matched to a Bilka ToGo product with its price, like with REMA 1000 – the plan's total, the budget and product search work; the list is kept in Home Assistant.
- Bilka ToGo's search key is read from its webshop when it is needed (and again if it changes). Unofficial, like REMA's: it may stop working if Bilka changes the webshop.

## [2.7.1] - 2026-10-25

### Fixed
- **The right item also when the AI writes it as a list:** an item must have the thing a line is about (*grønne bønner* are beans, never *grønne druer*). Written the other way round – "tomater, hakkede", "løg rødt", "oksekød hakket 8-12%", "mælk let" – the describing word came last and was taken for the thing, so "løg rødt" could become anything red. Describing words after the thing are now skipped, for every item.

## [2.7.0] - 2026-10-25

### Added
- **Choose the shop – also without REMA 1000.** The setup starts with a shop: REMA 1000 (log in, as before) or Netto, føtex, Lidl, Bilka, 365discount, MENY, SuperBrugsen, Kvickly, Brugsen, SPAR, Løvbjerg, Min Købmand or ABC Lavpris – no login. With another shop the meal plan is built on its offer catalogue (from Tjek), an item on offer gets the avis's price and the rest are free text, and the shopping list is kept in Home Assistant (the to-do entity as before). The setup lists what only works with REMA 1000.
- **Change the shop under Reconfigure:** meal plans, recipes, budget and settings are kept, and so are the entities and their ids.
- **Also on your own to-do list** (another shop): *Indstillinger → Butik → Send også til* puts what is sent on another to-do list too, e.g. Bring!, Google Keep or Home Assistant's shopping list.
- **Indstillinger → Butik** tells which shop is used and how to change it.
- A **one-time note** in the panel tells REMA families about the choice. Nothing changes for them.

### Changed
- With another shop: REMA's recipes, product search, nutrition, favourites and price comparisons are left out of the panel; the plan's total is the offers', the AI is told the budget is a guess (no "over budget" rounds), and the budget's forecast is only what the family books. Something typed on the shopping list is added as free text.

## [2.6.4] - 2026-10-25

### Fixed
- **DK-kogebogen found nothing:** its sitemaps only have its categories. Its recipes are read from the dinner categories (*hovedretter* and *suppe*), with their real names; at most 150 category pages a day.

## [2.6.3] - 2026-10-25

### Fixed
- **Madsider found too few recipes:** only the first part of each sitemap (and of a recipe page) was read. They are read whole now, so Louises madblog, Madens Verden, DK-kogebogen and Arla find all their recipes.
- **Real titles in the results:** some sites leave æ, ø and å out of their addresses ("Aben lasagne med salsiccia"); the hits shown get the title from their page.
- A sitemap that could not be read is tried again after half an hour instead of the next day, and a site that is down keeps the recipes it had.

## [2.6.2] - 2026-10-25

### Fixed
- A recipe read from microdata (Valdemarsro) was named after the site; it takes the page's heading now.

## [2.6.1] - 2026-10-25

### Fixed
- **Arla's recipes could not be read:** the site sends a header longer than Home Assistant's web client takes. Recipe pages (also links pasted in the collection) are read with room for it.
- **Recipes without JSON-LD:** a page with the recipe as microdata (*itemprop*) is read too, and a JSON-LD block with line breaks inside its texts. A recipe opened from *Madsider* on a page with no recipe data at all is read by the AI, like a pasted link.

## [2.6.0] - 2026-10-25

### Added
- **Recipes from known Danish recipe sites:** choose the family's sites in *Indstillinger → Opskrifter og madsider* – Valdemarsro, Madens Verden, Louises madblog, DK-kogebogen and Arla. *Opskrifter → Madsider* searches them; a recipe opens to be looked over and saved in the collection, with a link back to the site. *Vælg ret* in a new plan has a *Madsider* tab too.
- **Plans from the sites:** with *Brug madsidernes opskrifter, når madplanen laves* on, the AI is offered recipes from the sites for the week's main offers (chicken, salmon, minced beef …). A recipe it chooses is saved in the collection, and its ingredients go on the shopping list.
- The sites are searched by their sitemaps (read once a day, robots.txt respected), and a recipe is only read when it is opened or offered to the AI.

## [2.5.0] - 2026-10-25

### Added
- **Scan a recipe from a cookbook:** *Scan fra kogebog* under *Opskrifter → Opskriftsamling* takes a photo of the page (or several, when the recipe fills more than one) – or picks one from the phone's photos. The AI reads it, and the recipe opens to be checked and corrected before it is saved in the collection. The photos are made smaller in the browser and only kept while the AI reads them. Needs an AI Task that can read images (Google Gemini, OpenAI, Anthropic …); a conversation agent can't.

## [2.4.1] - 2026-10-25

### Fixed
- **Errors in the panel are in Danish** (Home Assistant words its errors in English, whatever the language).
- **Moving a dish in a plan the AI made a little wrong:** a dish on wednesday with an item from thursday's offers stopped every move in the plan. Only what a move itself breaks stops it now.
- **Minced beef is beef:** an avis offer on "hakket oksekød, grise- og kalvekød eller kyllingekød" put pork and veal on the list for a line that asked for beef (the hakkebøffer). The product must be the thing the line is about, also from an offer.

## [2.4.0] - 2026-10-25

### Added
- **Move a dish up or down:** arrows under 👍 and 👎 on each day of the plan swap the dinner with the day before or after. Leftovers follow the dinner they are from and never come before the day it is made; a dish built on an offer that starts later (thursday) isn't moved before it; days that have passed stay. The place under ❤️ is kept free.
- **Choose the dish for a day yourself** when making a new plan: *Vælg ret* next to each day opens the family's recipe collection, REMA 1000's recipes and (with Mealie) Mealie's recipes. The AI plans the rest of the week around it, and the chosen recipe is put on the day with its items on the list.
- **No leftovers on chosen weekdays** (*Indstillinger → Retter, favoritter og ønsker → Ingen rester disse dage*): the AI is told, and a plan with leftovers on one of those days is sent back.
- **The shop at the top of the shopping list**, and a **REMA button on every item** that puts just that item on the REMA list in the app right away (it leaves the basket like a sent item; the rest is sent as before).

### Changed
- **Recipes with taste.** The plan takes the items that give a dish its taste (onion, garlic, spices, herbs, stock, tomato purée …), and a recipe may add cheap flavourings, which then go on the shopping list. Dishes are made of the meat they traditionally are (hakkebøffer of beef), also when another meat is on offer. A recipe with "krydderier" as one ingredient, too few steps or meatballs formed of fried mince is sent back to the AI once.
- **A dish asked for on a day is kept:** "frikadeller på onsdag" in the wishes for the plan is checked like a fixed day, and the AI is told again if it puts something else there.

### Fixed
- A shopping item is only a product whose name has the thing it is about: *grønne bønner* became *STENFRI GRØNNE DRUER* because "grønne" fitted. Now it is beans or free text.

## [2.3.0] - 2026-10-24

### Added
- **A conversation agent can make the plans** ([#43](https://github.com/Dinnsen/ha-middagsro/issues/43)). AI services that only offer a conversation agent and no AI Task – such as **LiteLLM** – can now be chosen under *Indstillinger → Madplan og uge → AI til madplanen*, below the AI Tasks. The plan, the recipes, the swap suggestions and recipes read from a link are asked of the agent, which is told to answer in JSON. Home Assistant's own agent (*Home Assistant*) is not offered: it can't write a plan.

## [2.2.0] - 2026-10-23

### Added
- **Cards for your own dashboards**, included in the integration – no resource to add, nothing to install in HACS. Under *Add card* (search *Middagsro*), with a visual editor:
  - **Week:** the week's dinners on one line, tonight marked and in view.
  - **Tonight:** tonight's dish with time, servings and type, and tomorrow's.
  - **Tonight, large:** tonight's recipe as on the *Opskrifter* page, with ingredients and steps to tick off and the timers.
  - **Shopping:** the basket, what is sent, what is on the REMA list now, and *Send til REMA* (it asks first when the list costs more than the week's budget has left, as in the panel).
  - **Budget:** what is left of the week's food budget, per day, the bar with the even pace, and the month.
  - **Bubble:** tonight, the shopping or the budget as one Bubble Card button, with Bubble Card's measures and `--bubble-*` variables.
  The cards follow Middagsro live through the new `middagsro/subscribe` (the plans, the budget, the REMA list and midnight), and all cards on a page share one connection.
- **A pop-up from every card** with that page of the panel (the day's recipe, the basket, *Økonomi*). It is Home Assistant's own dialog, so it opens above everything, also inside a Bubble Card pop-up, and closes with the back button or by pulling it down. `tap_action: panel` opens the panel instead.
- **Addresses for the panel's pages:** `/middagsro/plan`, `/middagsro/recipes/<date>`, `/middagsro/shopping`, `/middagsro/budget` and so on. The address follows what is shown, so a reload or a link opens the same page.
- **+ REMA-listen in the searches:** a product found under *Søg i alle butikker* or in the basket's search can go **straight onto the REMA list in the app**, past the meal plan's list, also when there is a plan. *+ Indkøb* still puts it in the meal plan's basket.

### Changed
- **The theme reaches further:** the panel's cards take Theme Studio's glass blur (`--theme-studio-card-backdrop-filter`), and its dialogs Home Assistant's dialog scrim (and its blur) and corners. The cards and the pop-up use Theme Studio's raised surface, chip radius and pop-up border and shadow, and Bubble Card's pop-up background.

## [2.1.2] - 2026-10-22

### Fixed
- *Økonomi*: *Sparet på tilbud* and *Ud over madplanen* only count the lists sent since the budget began, and the latter isn't shown (as a negative amount) while less is booked than the lists cost.

## [2.1.1] - 2026-10-22

### Fixed
- `middagsro.register_purchase` takes the amount as a card payment shows it, as text from an iPhone shortcut: *600,00 kr.*, *kr. 1.234,50* or *DKK 1,234.50*.

## [2.1.0] - 2026-10-22

### Added
- **Food budget (*Økonomi*).** Enter the household's monthly amount for food (*Indstillinger › Madbudget*). It is spread over the month's days (5.000 kr. in October is 161 kr. a day, 1.129 kr. a week). What a week doesn't use carries on to the next weeks of the same month (and what it overspends is taken from them); a new month starts afresh on the 1st. Everything you book counts, also the nappies.
- **Book a purchase on the front page:** the amount from the receipt, the shop (REMA 1000, your other chains or *Andet*) and the day. The card shows what is left of the week, the amount per day for the rest of it, a bar with a mark for an even pace, and what the week's lists still to be bought are estimated at. The list you sent today can be booked with one tap.
- **The *Økonomi* page** (under *Mere*): the month as a chart (spent, an even pace and a forecast from your own pace over the last eight weeks or the week's lists), the last 12 weeks against their budget, the year month by month, and the averages that matter: per shopping day, extra trips, per adult per day, per shop, saved on offers and what was bought outside the meal plan. The purchases of the last two months can be deleted.
- **The meal plan keeps to the budget:** with a monthly budget, a new plan may cost what is left of its week (lists still to be bought before it are taken off; never below 40 % of the week's budget), and the AI is told to stay a bit below. Sending a list that costs more than the week has left asks first.
- **Told at 80 %:** optionally a notification (to the same place as the offer watch) when 80 % of the week's budget is used, once a week.
- **The action `middagsro.register_purchase`** books a purchase (amount, shop, day, note) and answers with what is left of the week and the month's forecast – for an iPhone *Transaction* automation with Apple Pay, a Siri shortcut or anything else.
- Sensors *Food budget left this week*, *Food budget spent this month* and *Food budget forecast for the month* (DKK; unavailable without a budget).

## [2.0.2] - 2026-10-21

### Fixed
- A favourite with a one-word name (*SMOOTHIE*, *SMØR*) is only "cheaper in Netto" when the offer names its brand or variety (Lovemade, Lurpak, quinoa & æble) – not just any smoothie or any butter.
- The badge on a favourite shows the price you pay in the other chain; the popup opens with that very offer at the top, with what it comes to for REMA's size, and a button that puts it on that chain's list.

## [2.0.1] - 2026-10-21

### Fixed
- **The list buys what the recipes use.** The overview's amounts are the AI's first guess; the recipes come after, for the household, and two dishes may share a line (the lasagne's and the hakkebøffer's minced meat). Now a line's packages grow to what the dishes need – never more than fourfold, never fewer – also after a dish is swapped or a recipe rewritten. The recipe writer is also told what is actually bought ("2 × 400 g").
- *Cæsardressing* finds REMA's *CÆSAR DRESSING*: a compound search word is also tried as two words, and matches a two-word name.

## [2.0.0] - 2026-10-21

### Changed
- **The panel stays out of your way.** The field you are typing in keeps its focus, caret and keyboard when the page is redrawn (while a plan is being made, after a toast), and the page is only redrawn when something actually changed. A toast no longer redraws the page at all.
- **No tap is lost.** Actions run one after the other: a tap while something else is in flight waits its turn instead of being ignored.
- **Timers ring wherever you are**: a cooking timer sounds and vibrates once, whatever tab is open, with a toast – and a chip in the toolbar counts down the next one (tap it to get to the recipe).
- **Back to the app, up to date**: coming back after a while (or while a plan is being made) reloads the plan and the list, so the partner's ticks and an automatic plan show up without a tap.
- The *older plan* banner now also shows on the shopping list and the week's recipes, so an old list isn't sent by mistake.
- The plan tab starts with tonight's dinner; the other chains' offers and prices follow below.
- Big lists (favourites, a chain's offers, the recipe collection) are redrawn a moment after the last keystroke, not on every one.
- A swipe inside a popup no longer changes the tab underneath, and leaving a chain's offers page lands on the plan again.
- *Sundhed* is only recalculated when the plan changed (or *Regn igen* is tapped).
- A problem drawing one page shows "Prøv igen" instead of a blank panel; the toast sits above popups and is announced to screen readers.

## [1.9.0] - 2026-10-21

### Changed
- **Steadier against REMA's and Tjek's hiccups.** A maintenance page instead of JSON, a busy server (429, 502-504) or a refused token right after it was renewed no longer end in tracebacks or a "log in again" prompt: busy answers are tried again after a moment, REMA's trouble is told apart from a wrong password, and only one token renewal runs at a time however many requests hit the wall together.
- **Sending can't double up.** Each item is marked sent the moment it is on the REMA list, so if REMA fails halfway the next send only sends the rest – and two sends can't run at once. The list is changed by one thing at a time (a send, a quick add, a clear).
- **Fewer requests to REMA**: the primary list's id is remembered for a while (and read again if the list is gone), Tjek's products of an offer are remembered for six hours, and the Tjek key isn't looked for again and again when the page can't be read.
- **Overvågning and other chains match better**: a watched text matches whole words (*ris* no longer fires on *Kg-pris*, *te* not on *tomater*), frozen is not fresh across chains, *Spar 30 %* is not a fat percentage, a 2 kg bag is not compared with a 500 g pack, *2 stk. / 175 g* is priced as two, *pr. 1/2 kg* is half a kilo, and a long description no longer spoils a match. A watched REMA product is also found in REMA's own next avis before REMA prices it. The matching runs off Home Assistant's event loop, so a long watch list no longer freezes anything.
- Comparing a plan's items with other chains counts from today, not the plan's first day, and skips what is bought.
- Food aviser called *Julemad* or *Haveavis* are no longer dropped as non-food.

### Fixed
- A damaged file of first-seen aviser no longer stops the offers; entries older than 90 days are forgotten.
- The dinner sensor and the calendar are no longer polled (they are told when plans change); the calendar's end date is exclusive, as Home Assistant expects.
- The account's stored plans and offers are deleted when the account is removed.
- Diagnostics no longer include the family's allergies and what they avoid (counts only), and include the chains and watch list state instead.
- A login the site itself fails (maintenance, a changed page) shows "cannot connect" instead of an unknown error with a traceback.

## [1.8.1] - 2026-10-21

### Fixed
- The plan check no longer calls these repeats: *pasta med kødsovs* and *pasta carbonara*, *tomatsuppe* and *græskarsuppe*, *kyllingegryde* and *oksegryde* – what is on the pasta is the dish, and only kinds that define a dish (pizza, lasagne, burger, frikadeller …) count as the same. *Laksefilet* is still *laks*.
- A fixed day passes its check when the dinner is what the day says (*rugbrød med æg* on *Rugbrødsdag*) or the AI marks it as the fixed day; before, the default rye-bread thursday failed every time and cost two needless AI rounds.
- When the AI is asked to put a plan right, it is shown its own previous plan and told to change only the days named, so the rest stays.
- The shopping list from the family's own recipes: an item two recipe days share is bought for both, a line one of them keeps is no longer dropped, and *løg* no longer takes the *hvidløg* line (nor *mælk* the *havremælk*).
- Recipe amounts like *1½ dl*, *1/2 l* and *2 x 400 g* are read right, and the recipe on the day is scaled to the household like the shopping list (with the servings it is for now).
- *Overrask os* is checked like any other plan (leftover days, time, dislikes).
- A milk allergy no longer prefers lactose-free dairy, which still has milk protein.

## [1.8.0] - 2026-10-21

### Changed
- **The plan is checked, not just asked for.** The AI often broke the rules (salmon three weeks running, a favourite remade its own way, pita bread with a kebab pizza). Now every plan is checked after the AI answers: no dish from the last weeks again (by its main dish – *laks med pasta* is *laks med ris*), nothing the family dislikes, no dish twice in a week, the right number of leftover days from a double portion, the vegetarian count, fixed days (*torsdag: rester* must be leftovers), the weekday time limit and the budget. What is wrong goes back to the AI, up to twice, and the best try is kept. What it still couldn't fix is shown on the plan, under the price.
- **The last weeks** are what the family actually had: for every date the plan that was sent (or the newest), not every draft that was ever made – and the favourites and recipes they just had are not offered as inspiration.
- **Your own recipes are used as they are.** A dinner that is one of your favourite dishes, or a ❤️ recipe in the collection, uses that recipe – its ingredients go on the shopping list in amounts for your household (children count for less), with the REMA products it names – instead of the AI's own version of the dish. The AI is told so for every favourite that has a recipe, and the plan is tied to it even when the AI forgets.
- **Products:** a dish made of the ingredient is not the ingredient (a kebab pizza is no kebab, a chicken wrap no chicken), fruit and vegetables are fresh unless the line says frozen (*frisk broccoli* was frozen broccoli), and frozen is not fresh the other way round.
- The AI is told how many adult portions the household eats, so amounts fit (a one-year-old is not an adult).
- Swapping a dish also keeps away from the last weeks' dishes, and a dish from the collection uses the family's recipe.

## [1.7.0] - 2026-10-20

### Added
- **Faste varer only once on the REMA list** (*Indstillinger → Indkøb og varer → Faste varer hver uge*): with *Send ikke faste varer, der allerede står på REMA-listen* on, a must-have that is on the list in the REMA app and not bought is not sent again, so its amount isn't added on top. The note after sending says how many were already there. Off by default ([#28](https://github.com/Dinnsen/ha-middagsro/issues/28)).

## [1.6.0] - 2026-10-20

### Added
- **Overvågning (watch list)** at the top of *Favoritter*. Tap the 🔔 on a favourite, a product card or a search result to watch it. The list shows where each watched item is on offer – in REMA (now, or from next week's avis) and in the chains chosen in the settings – with the price and a button that puts it in the basket (REMA) or on that chain's shopping list.
- Watch something REMA doesn't sell, or any brand: type it and choose *Overvåg "…" som tekst*. A text is on offer wherever an avis offer has all its words, REMA's own avis included.
- **Add favourites yourself**: a search field in *Favoritter* finds REMA's products; *+ Favorit* adds one next to the products with a heart in the REMA app (*Fjern* takes it off again).
- **Notifications only for the watch list** (*Indstillinger → Overvågning og beskeder*): choose the phone (Companion app) or a notification in Home Assistant. The list is checked every 3 hours, and each new offer is told once, with 🔔 in the title, 🛒 for REMA and 🏷️ for other chains, the product photo, and a tap opens Middagsro. *Tjek nu og send besked* checks right away.
- A **Ryd** button next to every search field.

## [1.5.0] - 2026-10-20

### Changed
- **Send empties the basket.** The items sent to the REMA app leave the list under *Indkøb*, and the next send only has what was added since – nothing ends up twice in the app. A note says how many items were sent and when, and **Genskab seneste kurv** puts the last sent items back (e.g. if the REMA list was lost). The plan's total still counts everything.
- The send buttons say how many items will be sent, and are greyed out when everything is sent.

### Fixed
- An offer from REMA's avis that the webshop doesn't sell (a *partivare*, e.g. a glue gun) can be put on the list: it gets the avis's name and price, and becomes REMA's product if REMA has it when the list is sent. Before, it failed with "REMA 1000 doesn't have that product".
- Searching in the basket also shows matching offers from REMA's avis, so partivarer can be found there.

## [1.4.4] - 2026-10-20

### Added
- Writing a recipe yourself (or editing one): type an ingredient and REMA's products for it show up under the field. Tap one to link the ingredient to that product – the shopping list then gets the very item when the recipe is put on the plan. *Fjern* takes the link off again.

## [1.4.3] - 2026-10-19

### Changed
- Each release has a `middagsro.zip` that HACS installs from, so GitHub counts the downloads – shown as a badge at the top of the README. Nothing changes in Home Assistant.

## [1.4.2] - 2026-10-19

### Changed
- The recipe pop-up is at most 80 % of the screen, with a ✕ at the top and the buttons at the bottom kept in place while you scroll. On a phone the fields sit two by two and the buttons are smaller.

## [1.4.1] - 2026-10-19

### Added
- Search in REMA 1000's recipes (*Opskrifter → REMA-opskrifter*), like on REMA's own site. Empty the field to go back to the popular ones.

## [1.4.0] - 2026-10-19

### Added
- **REMA 1000's recipes** under *Opskrifter → REMA-opskrifter*: popular, newest, *Avisopskrifter* and REMA's categories (*Aftensmad*, *Nem hverdagsmad*, *Mad for børn*, *Kødfri* …). Each card shows the time, a rough price and how many of its items are on offer now.
- A REMA recipe can be saved in the collection – with its photo and every ingredient linked to REMA's product – or put straight on a day of the plan. Saving it again updates the same recipe and keeps its rating.
- In the plan: tap a dish and **Vælg en REMA-opskrift** to swap it for one of REMA's. The shopping list gets the products the recipe is made for; basic items only when the family doesn't have them.

## [1.3.1] - 2026-10-19

### Fixed
- Days skipped at the start of a plan ("vi har mad søndag til tirsdag") belong to that plan, so an older plan's dishes no longer fill them in the week, the calendar or the *dinner today* sensor.

## [1.3.0] - 2026-10-19

### Changed
- One plan for the week. The plan page no longer splits the week into *Resten af denne uge* and the newest plan: it shows every day from the family's first weekday to the last planned day as one plan, *Madplan uge 43*. Each day comes from the newest plan that covers it, so a plan made from Wednesday replaces the old one from Wednesday on, also on the days it skips. Next week's plan follows under its own week heading, and days that have passed are dimmed. When days come from an older plan, the price says which days the shopping list covers.
- The week's recipes, *Sæt på madplanen* from the collection, the calendar and the *dinner today* sensor use the same rule, so they always show the same dinner for a day.

## [1.2.5] - 2026-10-19

### Fixed
- Deleting a meal plan updates the meal plan sensor and calendar right away; before, they showed the deleted plan until the next change.

## [1.2.4] - 2026-10-19

### Fixed
- A meal plan can no longer be made for a week whose avis isn't out yet. Before, it was made with the running week's prices, which end before the plan starts. Until the new avis is out, *Første dag* is today (the rest of this week), the date picker stops at the last day of the avis, and the plan ends that day. Once the new avis is out, the family's usual first day is back.

## [1.2.3] - 2026-10-19

### Changed
- The price comparison from favourites is smaller: at most 80 % of the screen, with a ✕ at the top and *Luk* at the bottom that stay in place while you scroll. Each result is two lines on a phone, with the button under the price.
- The help under the meal plan ("Tryk på en ret …") is behind a small ?.

### Fixed
- *Billigst* in a search is only the very kind asked for: REMA's search also finds near misses such as grisekød for oksekød, and those are left out. Items with other words that make them another product (oksekød 35 % grønt) or another fat % are still shown, but cannot be the cheapest.

## [1.2.2] - 2026-10-19

### Fixed
- The shops' logos fill their circle on phones too – in the search on the front page, the shopping list and favourites they were drawn at the size of a product photo, so only a corner showed.
- Tapping a shop on the front page opens its page at the top; before, the page's start was hidden under the bar at the top, so it looked as if it jumped down to the search field.

## [1.2.1] - 2026-10-19

### Fixed
- The results of a search on the front page go away again: empty the field (or tap its ✕), tap *Ryd*, tap *Madplan* again or go to another tab.

## [1.2.0] - 2026-10-19

### Added
- **REMA 1000 among the shops on the front page:** its logo comes first, and its page shows all the offers in REMA's avis; *+ Indkøb* puts one on the shopping list (as REMA's product, or the avis's text for an item only sold in the shops).
- **Search every shop** under the logos: a product's prices at REMA and in the other shops' offers, compared per kilo, litre or piece, with the cheapest marked. Put it on the REMA shopping list or on the cheaper shop's list.
- **Favourites:** every favourite has *Sammenlign priser*, which opens the same comparison; when another shop is cheaper, its logo and price are shown and can be tapped.

### Fixed
- Favourites cheaper in another shop were missed when the other shop's name for it was a compound word or had more words ("mælk" in "Arla Letmælk"); the chains' logos are now always read.

## [1.1.0] - 2026-10-19

### Changed
- **The integration's id and folder are now `middagsro`** (before `rema1000`), and the repository is `Dinnsen/ha-middagsro`. Add **Middagsro** under *Add integration* after updating: it finds the old REMA 1000 setup and moves the meal plans, settings, recipe collection, device and entities over – the entities keep their IDs, and there is no new login. Actions are now `middagsro.…`. The home-screen app's old address (`/rema1000_app/app.html`) still works.

## [1.0.0] - 2026-10-19

The integration is now called **Middagsro**. It is still about REMA 1000 and its shopping list; the new name and icon are its own.

### Changed
- **New name, icon and logo:** Middagsro, with an AI spark over a bowl between a knife and fork. The panel, the sidebar, the home-screen app, HACS and the device are renamed. The technical id stays `rema1000`, so installations, automations and entity IDs are unchanged (new installations get `middagsro_…` entity IDs). The repository is now `Dinnsen/ha-middagsro`; GitHub forwards the old address.
- **Settings in sub-pages:** meal plan and week, the family, dishes, shopping, what the AI must remember, nutrition, other shops, Mealie and the app – each with a summary of what is chosen.

### Added
- **Recipe collection** (*Opskrifter → Opskriftsamling*): search, sort and filter the family's recipes; open one in a popup to edit its name, times, ingredients and steps, or put it on the meal plan on a chosen day (its items go on the shopping list).
- **👍, 👎 and ❤️** on every dinner in the plan, in the rest of this week and on the recipe – and in the collection. ❤️ is a favourite (with 👍, and a red heart). Tap again to take it back; 👍 after 👎 changes it. The rated dish is saved in the collection with its recipe. New plans and swap suggestions use favourites and liked dishes when they fit the offers, and never disliked ones.
- **Add a recipe from a link:** the recipe is read from the page's recipe data (or by the AI from its text) and shown to be checked before it is saved. The link is not kept. Pages on the home network can't be read.
- **Overrask os** (surprise us): a meal plan with dishes the family has never had, still within budget, allergies and rules.
- **Offers from other shops** (*Indstillinger → Andre butikker*): Netto, Lidl, føtex, Bilka, 365discount, MENY, SuperBrugsen, Kvickly, Brugsen, SPAR, Løvbjerg, Min Købmand and ABC Lavpris, from their own aviser on Tjek. Their round logos on the front page open a page with their food offers. The shopping list and the favourites show when an item is cheaper in one of them that week (the same kind of item, compared per kilo, litre or piece). Tapping the logo moves the item to a list for that shop under the REMA list (not sent to the REMA app), where it can be ticked off, changed, deleted or moved back; *Ryd kurven* removes what was bought.

## [0.10.0] - 2026-10-18

### Added
- **Mealie** (when the official Mealie integration is set up in Home Assistant; switch it on under *Indstillinger → Mealie*):
  - **Start from the family's own recipes:** the AI is shown the recipes in Mealie and uses one when it fits the week's offers and the rules, else it makes up its own dish. A dish from Mealie keeps Mealie's ingredients and steps, and its shopping items follow the recipe. Swapping a dish suggests the family's recipes too.
  - **Gem i Mealie:** save one of the plan's recipes in Mealie, with ingredients, steps, servings and times.
  - **Mealie's calendar:** the plan's dinners are put in Mealie's meal planner – as the recipe when it is in Mealie, else as a note – and kept up to date when a dish is swapped or deleted or a day is skipped. *Sæt ugen i Mealie-kalenderen* does it by hand.

## [0.9.0] - 2026-10-18

### Added
- **Delete or skip a day:** tap a dish – also in *Resten af denne uge* – to delete it (the day is empty, and a new dish can be found with *Find en ret*) or skip the day. The dish's own items leave the shopping list, and its leftovers go with it.
- **Change shopping items:** tap an item in the shopping list to change how many, put another REMA product on it (search as in the shopping list) or delete it. An item changed by hand keeps its product when offers are matched again at 02:00. REMA's nutrition per 100 g is shown for the product.
- **Det skal AI'en huske:** standing points for every plan, recipe and suggestion – e.g. *Vi vil altid have frisk broccoli og fettuccine med spinat til laksefilet* – on the plan page and in the settings, written or dictated with the microphone (the browser's speech recognition, or Home Assistant's own speech-to-text in the app). Each point can be edited and deleted. The wishes for the next plan can be dictated too.
- **Nutrition targets** per adult's dinner: kcal from–to and protein/carbohydrate/fat in percent, aimed for as closely as possible. Recipes now come with the AI's estimate of the nutrition per portion.
- **Sundhed (health)** tab: nutrition per dinner and on average against the targets – the AI's estimate and as REMA's own product data adds up (nutrition per 100 g of the products bought) – the official Danish dietary advice for what the dinners hold (vegetables, fish and fatty fish, red meat, legumes) and the share of the basket with the Keyhole label, organic and ASC/MSC.

### Fixed
- **No zooming** in the panel and the home-screen app (pinch, double-tap and the zoom on text fields on iPhone).
- A new plan with skipped days no longer shows the running plan's dinners for those days under *Resten af denne uge*: the new plan's whole period replaces it.

## [0.8.1] - 2026-10-18

### Fixed
- **Offer items are matched again at 02:00 on the shopping day** (Thursday's at 02:00 on Thursday), when REMA has the offers' products and prices – also when the plan isn't sent automatically. A plan is made from the avis days before, when a new offer product isn't in REMA yet: week 43's salmon offer got 3 × 225 g salmon at the normal price, while REMA's *HEL LAKSEFILET* 600 g for 89 kr only appeared on Sunday. Sending the list also looks at the offers again first.
- A new button, *Opdatér tilbudsvarer*, in the shopping list does it by hand (for plans made before this version).

## [0.8.0] - 2026-10-17

### Added
- **Swap a dish:** tap a dish in the meal plan to see its recipe or get three other suggestions from the AI (following the family's rules and using the week's offers). The chosen dish gets its own shopping items – the old dish's items leave the list, items shared with other dishes stay – and a new recipe; leftovers of it follow along.
- **Basic items in the plan** (*Basisvarer i madplanen*): a window in the shopping list with the basic items from the settings (salt, oil, butter …) that the recipes use, with how much. *Tilføj til indkøb* puts one on the list as the REMA product that fits the family's rules (the recipe's own word is searched for, e.g. *hvedemel*).
- **Search and add products** to the plan's shopping list, both the shopping day's and the one for later in the week. Added items can be removed again.

## [0.7.0] - 2026-10-17

### Changed
- **Avis items REMA doesn't have yet.** Some offers are for products that aren't in REMA's webshop before the offer starts, or at all (a *partivare*, e.g. *REMA 1000 Laksefilet 600 g* for 89 kr in week 43). A meal plan item built on such an offer now gets the avis's name and price (*Avispris*) instead of another product at its normal price (3 × 225 g salmon for 132 kr). When the list is sent, the item is looked up again: REMA's product if it has it by then, otherwise free text with the avis's name, as the webshop does.
- **Automatic sending waits for REMA:** a plan made when the new avis is out is sent at 02:00 on the shopping day (the Thursday items at 02:00 on Thursday), when REMA has the week's products and prices. A waiting send survives a restart.
- **Recipes use the dish's own items.** The AI now says which items on the shopping list each dish uses, and the recipe gets only those (with what is bought), so the lasagne no longer uses the fresh tomatoes meant for the snack vegetables. Both prompts ask for the everyday ingredients a Danish family uses, such as chopped tomatoes in a can for meat sauce and lasagne.

### Fixed
- **Offers with products Tjek lists without REMA's id** (*Arla Skyr Airy* in the Karolines Køkken/Cheasy/Arla offer) are found by Tjek's name or the avis's text; before, only the products with an id could get the offer.
- An **insert** (*Uge 42 Indstik*), which is out on Wednesday before it starts, is no longer taken for next week's avis. Its offers are in the week's avis already, so it isn't read.

## [0.6.2] - 2026-10-17

### Fixed
- **Meal plans:** a product found through an offer must still be what the item is (no meatballs for kebab when the AI picks the wrong offer), and when several products cost the same, the biggest package is chosen.

## [0.6.1] - 2026-10-17

### Fixed
- **Meal plans:** when the AI searches more broadly than the item is called (*laks* for *Laksefilet*), products that are what the item is called are preferred, so salmon fillet isn't swapped for a cheaper salmon pastry.

## [0.6.0] - 2026-10-17

### Changed
- **Avis offers are matched to REMA's products by id.** Tjek, which publishes the avis, knows which of REMA's products each offer covers (the webshop shows them when you open an offer). Favourites and meal plans now use those product ids, so the right products get the avis price – also when the names differ (*Lækkert & Nemt Grøntsagsblanding*, *grise- og kalvekød*). An offer whose products aren't in the webshop (a *partivare*) gives no avis price. The strict text match from 0.5.6 is only used when an offer can't be looked up.
- A meal plan item built on an offer gets one of that offer's own products, fetched directly from REMA.
- *Gravad laks* is no longer chosen for salmon fillet.

## [0.5.9] - 2026-10-17

### Fixed
- **Meal plans**, found with a test plan on the real avis for week 43:
  - An item REMA already has at an offer price still gets the avis's lower price next week (minced chicken 25 kr in the avis, not this week's 29 kr).
  - When the AI's search word only finds something else (*laks*: smoked salmon), the item's own name is searched too (*Laksefilet*), and smoked (*varmrøget*, *koldrøget*) products count as different products.
  - *Ved køb af flere end 6 stk.* in the avis text is a limit, not a size.

## [0.5.8] - 2026-10-17

### Fixed
- **Avis sizes** are compared per kind (grams, litres, pieces), so a piece count in the avis text no longer hides the weight or volume: a 6-pack of 1.98 l Pepsi Max is not the 1.5 l offer, and *Kærgården* 200 g is found again. Purchase limits (*Max. 6 stk.*) are not read as sizes.

## [0.5.7] - 2026-10-17

### Fixed
- **Avis offers**, found by checking 0.5.6 against the real avis: a brand in front of an offer is for all of it (*Lotus Premium Toiletpapir eller køkkenruller* is not REMA's kitchen roll), a heading of one word only covers every variety when the size is of the same kind (*Kærgården* 200 g, but *Æbler* is not apple juice), and pieces count as a size (8 eggs are not the offer on 10).

## [0.5.6] - 2026-10-17

### Fixed
- **Avis offers are matched strictly** to REMA's products, in meal plans and in the favourites. A product only gets an offer's price when the offer is for that very product: every word of its name is in the offer, the brand fits (REMA's own cream doesn't get the price of Karolines Køkken's), the size is in the offer's range, the fat percentage is the same (8-12%, not 15-18%) and organic matches organic. Before, a loose match put wrong products and prices on the list, e.g. smoked salmon for a salmon fillet offer, an egg stand for eggs, and many wrong favourites next week. A favourite or item that doesn't fit an offer is better shown at its normal price than at someone else's.
- **Meal plans:** an item built on an offer gets the product that offer is for (also searching for the offer's own name), and otherwise the best normal match. Weighed items are matched to products sold by weight, so 3 kg potatoes are no longer one sweet potato. Short words only match the end of a compound word (*æg* is *skrabeæg*, not *æggestand*).

## [0.5.5] - 2026-10-17

### Changed
- **Favourites this week** use REMA's own prices, as in the app. On Saturday, when REMA has no price, the last known one is used until REMA's new prices start on Sunday at 02:00. Offers in the avis that start Thursday are shown before that with the avis price and a blue *fra tor* badge; from Thursday 02:00 REMA's price is used.
- **Favourites next week** use the avis's prices as soon as the avis is out (REMA only has them from Sunday 02:00), with the avis text, so you see what the offer covers. Thursday offers get the blue badge.
- **Meal plans** use the avis price for items built on an avis offer while REMA doesn't show the offer yet, marked *Avispris*. Only for the product that is on offer (an organic product doesn't get the price of a non-organic offer).
- **Two baskets** with *Vi handler også sidst på ugen*: the shopping list is split into the shopping day and Thursday, each with its own send button. *Send til REMA-listen* and automatic sending send only the shopping day; the Thursday items are sent on their own. The action `rema1000.send_meal_plan` has a new field `part` (`main`, `late` or `all`, default `main`).
- Before-prices: during an offer REMA often has no normal price; the normal price after (or before) the offer is shown.

## [0.5.4] - 2026-10-17

### Added
- **Offers from Thursday:** a new setting, *Vi handler også sidst på ugen* (we also shop late in the week). Off (the default), the meal plan only uses offers that run on the shopping day, so no dish is built on an offer you can't get yet. On, the AI may use offers that start Thursday in dishes from that day, and those items are marked *Købes tor* (buy Thursday) and priced on that day.
- **Favourites:** offers that only start Thursday are found too and marked *fra tor* until they start – this week and next week.

## [0.5.3] - 2026-10-17

### Fixed
- **Saturdays:** REMA's prices for the week end before the avis does, so on Saturdays many products had no price and the week's offers were missing – in the favourites and in meal plans made that day. A price that ended now lasts until the week turns at Sunday 00:00 (unless a new price replaced it), like in the shop.
- **Favourites next week** are checked in the middle of the coming avis week. The check ran an hour after the avis starts, before REMA's prices for that week begin, and found no offers.
- **Meal plans for next week** are priced on the plan's first day, so prices, offers and the total match the week you shop in and the avis the dishes are built on. Something typed for the list is still priced now.

## [0.5.2] - 2026-10-17

### Fixed
- When tonight is skipped in the running plan, the rest of its week is still shown on the plan page and in the recipes.

### Security
- The home-screen app no longer loads its Home Assistant connection library from a CDN; it is bundled with the integration (home-assistant-js-websocket 9.4.0, Apache-2.0).

### Docs
- README in English, with the Danish README in `README.da.md`.
- `SECURITY.md` for private vulnerability reports, and issue forms for bugs and ideas.

## [0.5.1] - 2026-10-17

### Changed
- The knife and fork sit in the centre of the round badge on the icon (panel, HACS and the home-screen app).

## [0.5.0] - 2026-10-17

### Added
- **Ønsker til madplanen:** a button on the plan page opens a small popup for free text, e.g. what in the fridge must be used before a date, or a dish on a given day. The wishes are used in the next plan only (also when it is made automatically) and then removed.
- **Tonight and the rest of this week:** while next week's plan is ready, the plan page shows the remaining dinners of the plan that is running now, and the recipes open on tonight's dish.
- **Favourites this week and next week:** a switch between *Denne uge* and *Næste uge*. Favourites that look like something in the avis are checked with REMA 1000 at a time that avis runs. Until next week's avis is out, *Næste uge* shows this week's offers.
- Every button that uses AI is marked with an AI icon, and so is the *Make meal plan* button entity.

### Fixed
- Favourites on offer this week are checked against the avis too, not only by the single price in REMA's favourites list, which could leave the list empty.
- The plan's name ("Madplan uge 43") is set from the plan's dates instead of by the AI, which could copy the example week.
- Avis dates in the panel are shown as local days (an avis starting 22:00 UTC the day before showed one day early).

## [0.4.0] - 2026-10-13

The first release ready for HACS, on the Platinum level of Home Assistant's quality scale.

### Added
- **Change login** (*Reconfigure*) for e-mail and password.
- **Diagnostics** with e-mail, password, tokens and personal data removed.
- **Repairs:** a message when no AI task is set up for the meal plan.
- Translated error messages (Danish and English) everywhere.

### Fixed
- In the panel on a computer, the *Tilbud* and *Øko* badges stay next to the product name instead of filling the row.
- On a phone the plan's price lines up with the rest of the card.

### Quality
- Full test suite with at least 95 % coverage, strict typing, Ruff, hassfest and HACS validation on every change.

### Docs
- New README with screenshots of every feature, installation, set-up, every setting, entities, actions, examples, troubleshooting and removal.
