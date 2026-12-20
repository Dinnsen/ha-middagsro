<p align="center">
  <img src="docs/images/hero.jpg" alt="Middagsro: ugens aftensmad, madplanen og indkøbslisten på tre telefoner" width="100%">
</p>

<p align="center">
  <a href="https://github.com/Dinnsen/ha-middagsro/releases"><img alt="Version" src="https://img.shields.io/github/v/release/Dinnsen/ha-middagsro?style=flat-square&label=version&color=0e2a8a"></a>
  <a href="https://github.com/Dinnsen/ha-middagsro/releases"><img alt="Beta" src="https://img.shields.io/github/v/release/Dinnsen/ha-middagsro?include_prereleases&style=flat-square&label=beta&color=7c3aed"></a>
  <a href="https://github.com/Dinnsen/ha-middagsro/releases"><img alt="Downloads" src="https://img.shields.io/github/downloads/Dinnsen/ha-middagsro/total?style=flat-square&label=downloads&color=0e2a8a"></a>
  <a href="https://hacs.xyz"><img alt="HACS" src="https://img.shields.io/badge/HACS-brugerdefineret-41BDF5?style=flat-square"></a>
  <img alt="Home Assistant 2026.1+" src="https://img.shields.io/badge/Home%20Assistant-2026.1%2B-18BCF2?style=flat-square&logo=homeassistant&logoColor=white">
  <img alt="Kvalitetsskala: Platin" src="https://img.shields.io/badge/kvalitet-platin-7f8c99?style=flat-square">
  <a href="https://github.com/Dinnsen/ha-middagsro/actions/workflows/tests.yml"><img alt="Tests" src="https://img.shields.io/github/actions/workflow/status/Dinnsen/ha-middagsro/tests.yml?branch=main&style=flat-square&label=tests"></a>
  <a href="#testet-før-udgivelse"><img alt="3.309 tests" src="https://img.shields.io/badge/tests-3.309%20best%C3%A5et-16a34a?style=flat-square"></a>
  <a href="LICENSE"><img alt="Licens: MIT" src="https://img.shields.io/badge/licens-MIT-97ca00?style=flat-square"></a>
  <a href="https://buymeacoffee.com/dinnsen"><img alt="Buy Me a Coffee" src="https://img.shields.io/badge/Buy%20Me%20a%20Coffee-st%C3%B8t-ffdd00?style=flat-square&logo=buymeacoffee&logoColor=black"></a>
</p>

# Middagsro – madplan og indkøb i Home Assistant

🇬🇧 [Read this in English](README.md)

**Middagsro** lægger ugens aftensmad ud fra **rigtige opskrifter og butikkens tilbud**, finder de rigtige varer
i de rigtige mængder, tjekker familiens allergier og sender indkøbslisten til butikken – valgt af den AI,
I har i Home Assistant, eller efter jeres egne regler uden AI. Den viser også opskrifterne i køkkenet og
holder styr på madbudgettet og det, I har hjemme.
Vælg REMA 1000, Bilka, Nemlig.com eller en af 14 kæder. REMA-listen og BilkaToGo-kurven kan bruges direkte;
andre butikker bruger en liste i Home Assistant.

> [!NOTE]
> Uofficiel integration, ikke lavet af eller tilknyttet REMA 1000 eller de andre kæder, den viser tilbud fra. REMA 1000 har ikke et offentligt API, så integrationen bruger de samme kald som rema1000.dk og webshoppen. Den kan holde op med at virke, hvis REMA ændrer deres side. Til personlig brug i Danmark.

## Indhold

<table>
<tr>
<td valign="top" width="50%">

- [Overblik](#overblik)
  - [Nyt i 3.3 (beta)](#nyt-i-33-beta)
- [Testet før udgivelse](#testet-før-udgivelse)
- [Krav](#krav)
- [Installation](#installation)
  - [Med HACS (anbefalet)](#med-hacs-anbefalet)
  - [Manuelt](#manuelt)
  - [Opdatering fra REMA 1000-integrationen (før 1.1.0)](#opdatering-fra-rema-1000-integrationen-før-110)
- [REMA 1000s robottjek: appen Middagsro login](#rema-1000s-robottjek-appen-middagsro-login)
- [Opsætning](#opsætning)
  - [Bilka med BilkaToGo-kurven](#bilka-med-bilkatogo-kurven)
- [Indstillinger i panelet](#indstillinger-i-panelet)
- [Entiteter](#entiteter)
- [Handlinger](#handlinger)
- [Eksempler](#eksempler)
- [Sådan virker det](#sådan-virker-det)
- [Kendte begrænsninger](#kendte-begrænsninger)
- [Fejlfinding](#fejlfinding)
- [Fjern integrationen](#fjern-integrationen)
- [Privatliv](#privatliv)
- [Støt projektet](#støt-projektet)
- [Licens](#licens)

</td>
<td valign="top" width="50%">

**[Funktioner](#funktioner)**
- [Skift mellem butikker](#skift-mellem-butikker)
- [Ugens madplan – rigtige opskrifter, valgt med AI](#ugens-madplan--rigtige-opskrifter-valgt-med-ai)
- [Opskrifter til køkkenet](#opskrifter-til-køkkenet)
- [Allergier](#allergier)
- [Den billigste indkøbsliste – direkte i REMA-appen](#den-billigste-indkøbsliste--direkte-i-rema-appen)
- [Dine favoritvarer på tilbud](#dine-favoritvarer-på-tilbud)
- [Madbudget (*Økonomi*)](#madbudget-økonomi)
- [Kvitteringer](#kvitteringer)
- [Historik](#historik)
- [Familiens favoritretter og retter, I ikke kan lide](#familiens-favoritretter-og-retter-i-ikke-kan-lide)
- [Opskriftsamling – 👍, 👎 og ❤️](#opskriftsamling----og-)
- [Månedens frysermad](#månedens-frysermad)
- [Spisekammer](#spisekammer)
- [Overrask os](#overrask-os)
- [Tilbud fra andre butikker](#tilbud-fra-andre-butikker)
- [Del listen i eTilbudsavis (forsøg)](#del-listen-i-etilbudsavis-forsøg)
- [Sundhed](#sundhed)
- [Indstillinger i undermenuer](#indstillinger-i-undermenuer)
- [Tilpas menuen](#tilpas-menuen)
- [Lavet til køkkenet og sofaen](#lavet-til-køkkenet-og-sofaen)
- [Mealie](#mealie)
- [Kort til dashboards](#kort-til-dashboards)
- [Lys og mørk tilstand](#lys-og-mørk-tilstand)
- [App på hjemmeskærmen](#app-på-hjemmeskærmen)

</td>
</tr>
</table>

<p align="center"><img src="docs/images/flow-da.jpg" alt="Sådan bliver ugen til: tilbud og opskrifter, AI'en vælger retter, Middagsro tjekker reglerne, varer og mængder, listen sendes" width="100%"></p>

## Overblik

<table>
<tr>
<td width="33%" valign="top"><img src="docs/images/crop-plan.png" alt="Ugens aftensmad med tid, rester og pris" width="100%"><br><b>Ugen på ét blik</b><br>Rigtige retter, rester der siger hvor mange aftener, og prisen for hele ugen.</td>
<td width="33%" valign="top"><img src="docs/images/crop-day.png" alt="En aftensmad åbnet som opskrift med Skift, Flyt, Rester og mængderne" width="100%"><br><b>Hver aften er en opskrift</b><br>Tryk på en dag: skift, flyt, rester, gæster. Mængderne passer til jeres husstand.</td>
<td width="33%" valign="top"><img src="docs/images/crop-check.png" alt="En vare der bør tjekkes: Rigtig, Forkert vare eller Har det, med andre varer" width="100%"><br><b>Sikker betyder sikker</b><br>En vare vælges kun, når navn og vare passer. Ellers får I ét kort spørgsmål.</td>
</tr>
<tr>
<td width="33%" valign="top"><img src="docs/images/crop-allergy.png" alt="Retter der ikke passer til familiens allergi, mærket Har æg i" width="100%"><br><b>Allergier tjekket overalt</b><br>Retter, trin, noter og varer. Intet med et allergen sendes uden jeres ja.</td>
<td width="33%" valign="top"><img src="docs/images/crop-send.png" alt="Varerne er på listen: send dem til REMA-appen nu eller ikke nu" width="100%"><br><b>Én sending</b><br>Listen kommer på butikkens liste og med ét tryk mere i REMA-appen.</td>
<td width="33%" valign="top"><img src="docs/images/crop-lists.png" alt="REMA 1000-listen med madplanens varer og priser" width="100%"><br><b>Lister der følger retterne</b><br>Skift en ret, og listen følger med – intet tabt, intet købt to gange.</td>
</tr>
</table>

<p align="center"><img src="docs/images/devices-da.jpg" alt="Middagsro i en browser på computeren og på en telefon i mørk tilstand" width="100%"></p>

### Nyt i 3.3 (beta)

- **Madplaner kun fra rigtige opskrifter** – jeres samling, REMA's opskrifter, jeres madsider og Mealie. AI'en vælger; den finder ikke længere selv på retter, mængder eller varer. Virker også uden AI.
- **De rigtige varer i de rigtige mængder** – en vare vælges kun uden spørgsmål, når den virkelig er det, opskriften beder om.
- **Allergier tjekket fra ret til pakke** – opskrifter, trin, noter, REMA's egne ingredienslister, og et ja gælder kun den vare (og butik), I så.
- **Én liste, der følger retterne**, sikret mod tabte svar, genstart, strømsvigt og to telefoner på én gang.
- **Familien er den samme i alle butikker**: husstand, allergier, ønsker og regler følger med, og den nyeste ændring vinder.

Læs det hele i [ændringsloggen](CHANGELOG.md). HACS tilbyder betaer, når I slår *Vis betaversioner* til for Middagsro.

## Testet før udgivelse

<p align="center"><img src="docs/images/tested-da.jpg" alt="Testet før udgivelse: 3.309 tests, 16 angrebsrunder, 48 AI-agent-kørsler, ca. 30 timer over 4 døgn" width="100%"></p>

Version 3.3 blev bygget og derefter angrebet i runder, før betaen blev udgivet (16.–19. december 2026):

| Hvem | Hvad de gjorde |
|---|---|
| **Byggere** | AI-agenter byggede hver del – opskrifter og planer, varer og mængder, allergier, listerne og skærmene. |
| **Angribere** | Friske agenter, der ikke havde set arbejdet, prøvede at få det til at gå galt: 26 angreb i 16 runder, hver med fejlende tests som bevis. |
| **Rettere** | Hver fejl blev rettet ved roden, og angriberens bevis blev en fast test. Næste runde angreb rettelserne. |
| **Port** | Betaen kom ud, da en runde ikke fandt flere alvorlige fejl. De sidste runder fandt kun sjældne kanttilfælde, som også blev rettet. |

Det her blev kørt:

- **3.309 automatiske tests** består (fra 931 i 3.1.4), plus `ruff`, streng `mypy` og hassfest/HACS-tjek ved hver ændring.
- **Familiesimuleringer:** 1.700+ simulerede familieuger med allergier i REMA 1000, Bilka, Lidl og Nemlig, hvor den simulerede AI svarer godt, forkert, med opdigtede retter, med vrøvl eller slet ikke – i de sidste kørsler blev 0 varer med et allergen sendt uden familiens ja.
- **Madplan-dommer:** 560 planer (14 husstande × 5 butikker × 4 uger, med og uden AI) bedømt af en uafhængig dommer: 0 regler brudt.
- **Liste-gennemløb:** 5.000+ tilfældige familieforløb i 4 butikker, og hvert trin prøvet med en butik, der fejler én gang, med strømsvigt og med to skærme på én gang – 0 varer tabt, 0 købt to gange.
- **Varer og navne:** 1.200+ rigtige varenavne fra butikkerne tjekket for allergener (96 % fanget i det sidste friske sæt; resten bliver spurgt om), og nye opskriftslinjer tjekket for rigtig vare og mængde.

Testene ligger i [`tests/`](tests). Kør dem med `pytest`; de lange gennemløb kører med `DRIFT_FULL=1 pytest tests/test_drift_sweeps.py`.
Tests kan ikke love, at intet nogensinde går galt – læs altid på pakken, når nogen har en allergi, og [fortæl, hvad I finder](https://github.com/Dinnsen/ha-middagsro/issues).

## Funktioner

Integrationen lægger et **Middagsro-panel** i sidebaren. Det følger dit Home Assistant-tema, lys og mørk tilstand, og virker lige godt på computer, tablet og telefon, hvor fanerne ligger i bunden, og man kan stryge mellem dem.

### Skift mellem butikker

Når flere butikker er tilføjet, vælger I den aktive butik i **Vi handler i**.
Tag den viste madplan med og få varer/priser tilpasset den nye butik, eller start
en ny plan. Historikken beholdes, og allerede sendte varer sendes ikke igen.
Valget kan huskes og nulstilles med **Spørg mig igen**. Den aktive butik huskes
efter genstart og bruges også af dashboardkortene.

Familie, allergier, basisvarer og madønsker følger med. Budget, faste ugevarer og
andre butiksindstillinger holdes separate. Login og Bilka-varehus ændres under
**Omkonfigurér**. Butiksskiftet sender ikke varer til kurven og bruger ikke AI.

### Ugens madplan – rigtige opskrifter, valgt med AI

<img src="docs/images/plan.jpg" alt="Ugens madplan med retter, tid, rester og pris" width="100%">

- **Kun rigtige opskrifter.** Planen laves af opskrifter, Middagsro kan læse: jeres opskriftsamling, REMA 1000's egne opskrifter, de madsider I har valgt, og jeres Mealie-opskrifter. Den AI, I har sat op i Home Assistant (en **AI-opgave**, fx Google Gemini, OpenAI eller Anthropic), vælger blandt dem til 1–14 dage, bygget op om ugens tilbud. Den skriver ikke længere selv retter, mængder eller indkøbsliste: listen regnes ud fra opskrifterne i mængder til jeres husstand.
- **Virker uden AI.** Er der ingen AI, eller svarer den ikke, for sent eller forkert, laves planen efter jeres egne regler af de samme opskrifter og får *Lavet uden AI*.
- **En ret, AI'en selv skriver,** kommer kun med, når I har bedt om den (et ønske, en fast dag, en favorit uden opskrift), eller når der er for få opskrifter. Den er mærket *AI-opskrift* og venter på jeres ja, før dens varer kan sendes.
- Planen følger jeres regler: budget, økologi, krav til æg og mælk, ting der skal undgås, allergier, antal vegetarretter, restedage, faste dage (fx rugbrødsdag), maks. tid på hverdage og jeres favoritretter.
- **Reglerne tjekkes af Middagsro, ikke af AI'en:** ingen ret fra de sidste uger (hovedretten tæller: laks er laks, uanset tilbehør), intet I ikke kan lide eller tåle, antal vegetarretter, faste dage, tid på hverdage og budget. En ret, der ikke kan købes sikkert, bliver skiftet, og en plan over budget bliver gjort billigere. Punkter under *Det skal AI'en huske* tjekkes også, når de kan læses. Det, der stadig ikke holder, står på planen.
- **Variation:** ikke samme tilbehør tre dage i træk (naan og ris tæller begge), fisk i ugen når en ret passer, samme kød højst to gange, og over 70 minutter på en hverdag kun for en ret, I selv har bedt om den dag.
- **Ønsker til madplanen:** skriv på almindeligt dansk, hvad I vil have i ugen – "fisk tirsdag", "fredag er vi ikke hjemme", "rester torsdag", "ingen rester", "brug fløden", "pasta højst én gang", "lav ekstra mandag", "6 gæster lørdag". Hvert ønske står på planen som holdt (✓) eller ikke (✗). Ønskerne bruges kun i den næste plan – også når den laves automatisk – og fjernes derefter.
- **Gæster pr. dag:** *Spiser − 4 +* på retten, eller gæster i ønskerne. Mængderne følger med, og en dag med gæster bliver aldrig en restedag.
- **Højtider:** juleaften, juledag og nytårsaften er tomme fra start, da de fleste familier har deres egen middag, og en fast rugbrøds- eller restedag flytter ikke ind på en helligdag. Tryk på dagen for forslag.
- **Spring dage over**, hvis I ikke spiser hjemme, og vælg selv første dag.
- **Én plan for ugen:** madplanen viser hele ugen, fra familiens første ugedag til den sidste planlagte dag, som én plan – også når den er lavet i flere omgange. Når næste uges plan er klar, kommer den under sin egen uge. Dage, der er gået, er nedtonet.
- **Opdater madplan:** ændrer I indstillingerne, efter planen er lavet, kan den opdateres i stedet for at laves forfra. Så beholdes så mange retter som muligt, også det I ændrede imens, og kun det nødvendige ændres. Kun før indkøbslisten er sendt.
- **Jeres egne opskrifter bruges, som de er**, med de varer de nævner, i mængder til jeres husstand.
- Planen siger, hvad den er tjekket for ("Retterne og varerne er tjekket for nødder og æg").
- Slå **automatik** til, så laves næste uges plan, når den nye tilbudsavis udkommer – og sendes evt. direkte til REMA-listen.
- **Tryk på en ret** for at åbne den som opskrift med **Skift**, **Flyt**, **Rester** og **Mere** (ingen madlavning, spring dagen over, Mealie, slet). Hver ændring har **Fortryd** i beskeden bagefter i stedet for en "Er du sikker?"-boks, og indkøbslisten følger med.
- **Skift** viser tre andre rigtige opskrifter, der passer til ugen, med tid, prisforskel ("+45 kr.") og tilbud – med eller uden AI. Eller vælg *Kun vegetar*, *Vælg i opskrifter* eller *Skriv selv*.
- **Flyt** flytter en ret til en anden dag – resterne følger med og kommer aldrig før den dag, maden laves.
- **Vælg selv retten** til en dag i næste madplan (*Vælg ret*): fra opskriftsamlingen, REMA's opskrifter eller Mealie. Resten af ugen planlægges omkring den.
- **Ingen rester på valgte ugedage**, fx i weekenden.
- **Det skal AI'en huske:** faste punkter til alle madplaner, fx “altid frisk broccoli til laksefilet” – skrevet eller dikteret.
- **Næringsmål** pr. aftensmad (kcal og fordeling af protein, kulhydrat og fedt), og fanen **Sundhed** med næring, kostrådene og mærker som Nøglehullet.
- Knapper, der bruger AI, er mærket med ✦.

<img src="docs/images/plan-tools.jpg" alt="En aftensmad åbnet som opskrift, en ret der ikke længere passer til en allergi, og en vare med sin note" width="100%">

*Tryk på en aftensmad: opskriften med Skift, Flyt, Rester og Mere, og mængderne til jeres husstand. En ret, der ikke længere passer til en allergi, siger det med Skift ret. Tryk på en vare på listen for at rette antal, skifte den ud eller se, hvad REMA skriver, den indeholder.*

### Opskrifter til køkkenet

<img src="docs/images/recipe.png" alt="Opskrift med afkrydsede ingredienser og en timer, der tæller ned" width="100%">

Ingredienser og trin i stor skrift. Kryds af undervejs, start en **timer** på hvert trin (den bipper og vibrerer, når tiden er gået, uanset hvilken fane der er åben, og en lille tæller øverst viser tiden – tryk på den for at komme tilbage til opskriften), og tryk **Hold skærmen tændt**, mens du laver mad. Restedage henviser til den dag, maden blev lavet. Er du ikke tilfreds med en opskrift, så lav den igen.

### Allergier

Fortæl Middagsro, hvad familien ikke tåler – de 14 allergener på EU's liste og alt andet med jeres egne ord ("allergisk over for kylling"; under feltet står, hvad Middagsro leder efter). Hver ret og hver vare på listen bliver tjekket, uanset hvor den kom fra: en opskrift, et tilbud, et tidligere valg eller en anden butik.

- **Har det i:** en vare, der er eller (næsten) altid indeholder allergenet, vises med grunden og sendes ikke uden jeres ja. Et ja gælder den vare, I så, i den butik I så den i.
- **Kan have det i:** en vare, der ofte indeholder det, og hvor navnet ikke siger det, bliver købt med noten *Læs på pakken*.
- **REMA's egen ingrediensliste** bliver læst for REMA-varer, når nogen i familien ikke tåler noget. Varen viser den under **Ingredienser** med allergenerne fremhævet, som REMA skriver dem, og siger, om listen er læst.
- **Retter tjekkes som en helhed:** ingredienser, noter, navn, fremgangsmåde og tip – også frostretter og rester. "Steg i smør", aioli eller pesto i trinene tæller, og en fri vare (fx kokosfløde) gør kun sin egen ingrediens fri. En opskrift fra en madside med allergenet bliver ikke brugt, og en ret, der ikke kan købes sikkert, bliver skiftet. Kommer en allergi til senere, får retterne på planen *Skift ret* og *Vi laver den alligevel*.
- **Det, I selv vælger,** får en advarsel med det samme, der hvor I valgte det. Faste varer og varer, I valgte, før en allergi kom til, venter på jeres ja – også efter *Fortryd*, et butiksskift og opdateringen fra 3.1.
- **Familien er den samme i alle butikker:** en allergi, I sætter i én butik, gælder i dem alle.

**Det tjekkes ikke.** Andre butikker end REMA giver ingen ingredienslister, så deres varer bedømmes kun på navnet. Lupin, honning, gelatine og "ikke stærkt" læses kun på navnet. Varer, der *kan have det i*, bliver købt. At intet er fundet, er intet løfte: varer ændres, og et navn kan skjule en ingrediens. **Læs altid på pakken.**

### Den billigste indkøbsliste – direkte i REMA-appen

<img src="docs/images/shopping.jpg" alt="Madplanens indkøbsliste med priser, en vare der bør tjekkes med Rigtig, Forkert vare og Har det, og butikkens liste under Lister" width="100%">

- **Madplan** er ugens indkøbsliste, regnet ud fra aftensmadens opskrifter i mængder til jeres husstand. Til hver ingrediens findes **den billigste vare, der opfylder jeres regler**. En vare vælges kun uden spørgsmål, når navn og vare passer begge veje – fedtprocent, økologi, frisk, frost eller dåse, fri for, hel eller skåret – og et tilbud skifter kun til samme slags. Ellers bliver I spurgt (*✓ Rigtig*, *Forkert vare*, *Har det*). En vare, butikken ikke har, kommer på listen med sine egne ord og noten *Ikke fundet hos REMA*; det er intet spørgsmål og stopper ikke sendingen.
- **Én liste, der følger retterne.** Hver ændring – skift, slet, flyt, rester, gæster, *Har det* – regner listen ud igen. Mangler der mere, kommer det som en ekstra linje; mangler der mindre, bliver det, der er sendt og ikke købt, taget af butikkens liste. Det købte og afkrydsede bliver aldrig købt igen. **Tjek hjemme** spørger om det, I måske har hjemme (*Har* / *Mangler*).
- **Send til butik** lægger varerne på butikkernes lister: dér, hvor hver vare er billigst, eller alt i én butik, med prisen ved hver mulighed. Med et [madbudget](#madbudget-økonomi) står der, hvis varerne bringer ugen over. Samme ark spørger **Send dem til REMA-appen nu** eller *Ikke nu* og husker svaret, så næste sending er ét tryk. *Sendt ✓* betyder, at det er i butikkens app; ellers står der, hvor mange varer der mangler dér, med en knap.
- **Intet købes to gange.** Hver vare bliver noteret, før butikken får den, så et tabt svar, en genstart eller et strømsvigt midt i en sending ikke giver dobbelt. Svarer butikken ikke, står det på planen med *Prøv igen*; det, butikken ikke tog af listen, prøves igen hvert 20. minut, og efter et døgn får I besked.
- **Lister** har én liste pr. butik med alt, der mangler, både fra madplanerne og jeres egne varer. Søgefeltet finder varer i alle butikker, også tilbuddene i REMA's avis.
- **Send varer** sender en butiks liste til butikkens app (REMA 1000, BilkaToGo eller Nemlig.com) eller til eTilbudsavis og flytter den mellem dem. En vare er enten på eTilbudsavis eller på butikkens liste, aldrig begge.
- **Handl nu** er til brug i butikken: én butik ad gangen, store rækker sorteret efter afdeling, og til sidst konteres beløbet på bonen.
- **Spar** viser, hvad alt i Lister koster, hvad der er billigere i en anden butik, og hvad det hele koster i én butik. **Tilbud** viser ugens tilbud i jeres butikker.
- **Ryd** fjerner det købte eller det hele, også dér, hvor det er sendt hen, og kan fortrydes.
- **To telefoner:** en ændring på den ene telefon vises med det samme på den anden, og trykker I på noget, der lige er ændret, står der det. Ændringer venter på tur, så ingen går tabt.
- **Basisvarer i madplanen** (*Flere muligheder*) viser de basisvarer (salt, olie, smør …), opskrifterne bruger. Mangler I en, så tryk **Tilføj til indkøb**, og varen findes efter jeres indstillinger.

<img src="docs/images/send.jpg" alt="Send til butik, og send dem derefter til REMA-appen nu eller ikke nu" width="100%">

### Dine favoritvarer på tilbud

<img src="docs/images/favorites.png" alt="Favoritvarer fra REMA-appen, der er på tilbud nu og i næste avis" width="100%">

De varer, du har givet et hjerte i REMA 1000-appen. Vælg **Denne uge** eller **Næste uge** for at se, hvilke der er på tilbud, med før- og nu-pris, og læg dem på listen med ét tryk. Denne uge viser REMA's egne priser som i appen. Næste uge viser avisens priser og tekst, så snart den er ude, for REMA har dem først søndag kl. 02. Tilbud, der først gælder fra torsdag, vises med et blåt *fra tor*-mærke, indtil de starter. Er næste uges avis ikke udkommet endnu, vises denne uges tilbud. Alle favoritter kan filtreres.

Søg i REMA's varer nederst i *Favoritter* for at tilføje jeres egne favoritter ved siden af hjerterne fra appen.

<img src="docs/images/watch.png" alt="Overvågning: hvor de overvågede varer er på tilbud, i REMA og andre kæder" width="100%">

**Overvågning.** Tryk på 🔔 på en favorit eller en hvilken som helst vare for at overvåge den – eller skriv noget, REMA ikke sælger, og overvåg det som tekst. Øverst i *Favoritter* ser du, hvor de overvågede varer er på tilbud: i REMA (nu eller fra næste uges avis) og i de kæder, du har valgt, med pris og en knap, der lægger varen i kurven eller på kædens indkøbsliste. Under **Indstillinger → Overvågning og beskeder** kan du få en besked på telefonen eller i Home Assistant, når noget fra overvågningslisten kommer på tilbud – og kun da. Listen tjekkes hver 3. time, og hvert tilbud nævnes én gang.

### Madbudget (*Økonomi*)

<img src="docs/images/budget.jpg" alt="Ugens madbudget som et hjul med det, der er tilbage, kontering af et beløb, ugens køb og måneden med prognose" width="100%">

Husstandens faste beløb til mad pr. måned, med hvert køb konteret – så I kan se, hvad der er tilbage af ugen, mens I handler, og madplanen holder sig inden for det.

- **Forsiden** viser, hvad der er tilbage af ugen og pr. dag resten af den, en bjælke med en streg for jævnt forbrug, og hvad ugens lister, der ikke er købt endnu, er anslået til. **Kontér et køb** lige under: beløbet på kvitteringen, butikken (REMA 1000, jeres andre kæder eller *Andet*) og dagen. Listen, I sendte i dag, kan konteres med ét tryk.
- **Beløbet fordeles på månedens dage** (5.000 kr. i oktober er 161 kr. om dagen, 1.129 kr. om ugen). Det, en uge ikke bruger, går videre til månedens næste uger, og det, den bruger for meget, trækkes fra dem; en ny måned starter forfra den 1. Alt, der konteres, tæller med – også bleerne.
- **Siden *Økonomi*** (under *Mere*): måneden som graf – brugt, jævnt forbrug og en **prognose** ud fra jeres eget tempo de seneste otte uger – de **seneste 12 uger** mod deres budget, **året** måned for måned og de seneste to måneders køb (slet et med ✕).
- **De gennemsnit, der giver mening:** pr. indkøbsdag (*Snit søndag*, *Snit torsdag*), ekstra ture, pr. voksen pr. dag (børn tæller mindre), pr. butik, sparet på tilbud og det, der er købt ud over madplanen.
- **Madplanen holder sig inden for det:** en ny plan må koste det, der er tilbage af dens uge (lister, der skal købes inden, trækkes fra, og aldrig under 40 % af ugens budget), og AI'en bliver bedt om at holde sig et stykke under.
- **Besked ved 80 %:** eventuelt en besked, når 80 % af ugen er brugt – én gang om ugen, samme sted hen som overvågningens.
- Tre sensorer – *tilbage denne uge*, *brugt denne måned*, *prognose for måneden* – til dashboards og automatiseringer.

<img src="docs/images/budget-year.png" alt="Gennemsnit pr. indkøbsdag, året måned for måned og de seneste køb" width="100%">

**Kontér af sig selv med Apple Pay (iPhone).** For butikker uden digitale kvitteringer (eller et kort du bruger alle steder) kan en kortbetaling kontere sig selv. Lav i *Genveje*-appen en personlig automatisering **Transaktion** for jeres Wallet-kort – vælg butikkerne (REMA 1000, Netto …), eller lad dem stå åbne, hvis kortet kun bruges til mad – og *Kør med det samme*. Tilføj Home Assistant-appens handling **Udfør handling**, vælg *Register a purchase*, og skriv i dens datafelt:

```json
{"amount": "Beløb", "store": "Forhandler"}
```

hvor *Beløb* og *Forhandler* ikke skrives, men indsættes som genvejens variabler (*Genvejsinput → Beløb* og *→ Forhandler*), så de står som blå bobler. Beløbet må gerne komme, som betalingen viser det (*600,00 kr.*). En Siri-genvej, der spørger om beløbet, virker på samme måde, og handlingen svarer med, hvad der er tilbage af ugen.

### Kvitteringer

Dine **digitale kvitteringer** fra REMA 1000 i Home Assistant, læst med den konto du allerede logger ind med.

- En **Seneste kvittering**-sensor med det nyeste køb: datoen er tilstanden, og beløb, butik, antal linjer og det brugte kort er attributter.
- Handlingen **`middagsro.get_receipts`** returnerer kvitteringerne (`limit`, og `since` for en startdato) – til et dashboard, en automatisering eller til at kontere dem mod budgettet.
- Kun REMA 1000-konti; den blokerer eller forsinker aldrig opsætningen og står blot tom, hvis REMAs backend ikke kan nås.

Kvitteringerne kommer fra REMAs Scan Selv-backend, som har sit eget login; Middagsro logger ind der med samme email og password, adskilt fra webshoppen, så du skal ikke gøre noget ekstra.

### Historik

<img src="docs/images/history.png" alt="Tidligere madplaner med pris og retter" width="100%">

Tidligere madplaner med pris, status og retter. Åbn en gammel plan, og send den til REMA-listen igen, eller slet den.

### Familiens favoritretter og retter, I ikke kan lide

<img src="docs/images/family-favorites.png" alt="Familiens favoritretter med hyppighed" width="100%">

Beskriv de retter, familien elsker, og hvor tit de skal på planen (hver uge, hver 2. uge, hver måned, kun når ingredienserne er på tilbud eller bare til inspiration). Retter, I ikke kan lide, kommer aldrig på planen.

### Opskriftsamling – 👍, 👎 og ❤️

<img src="docs/images/collection.jpg" alt="Opskriftsamlingen med søgning, sortering og tommel op, ned og hjerte" width="100%">

Fanen **Opskrifter** har tre sider: **Ugens opskrifter** som hidtil, **Opskriftsamling** og **REMA-opskrifter** (REMA 1000's egne opskrifter).

- **👍, 👎 og ❤️** på hver aftensmad i madplanen og på opskriften. 👍 gemmer retten i samlingen som en, I synes om, 👎 som en, I ikke synes om (den kommer aldrig på madplanen igen), og ❤️ som favorit (den får også 👍, og hjertet bliver rødt). Tryk igen for at fortryde; 👍 efter 👎 laver den om.
- **Søg, sortér og filtrér** i samlingen (navn, senest tilføjet, mest brugt, hurtigst; alle, favoritter, synes om, synes ikke om).
- **Tilføj en opskrift fra et link:** indsæt linket til en opskrift, og tryk på **Hent opskrift**. Opskriften læses fra siden (de fleste opskriftssider har den som data, ellers læser AI'en siden), og du kan rette den, før den gemmes. Selve linket gemmes ikke. Du kan også skrive en opskrift selv – skriv en ingrediens, og vælg en af REMA's varer til den, så indkøbslisten får præcis den vare.
- **Scan en opskrift fra en kogebog:** *Scan fra kogebog* tager et billede af siden (eller flere sider); AI'en læser den, og du tjekker og retter den, før den gemmes. Kræver en AI-opgave, der kan læse billeder.
- **Opskrifter fra madsider:** søg i Valdemarsro, Madens Verden, Louises madblog, DK-kogebogen og Arla under *Opskrifter → Madsider*, gem en opskrift i samlingen, eller lad madplanen selv finde retter dér (*Indstillinger → Opskrifter og madsider*). Den leder efter ugens tilbud og årstiden, udelader det, familien ikke tåler, og læser højst seks nye sider pr. madplan (to ad gangen, og robots.txt respekteres). En opskrift, der bliver brugt, gemmes med link til siden og de varer, der passer; vælger I en anden vare til den på indkøbslisten, husker opskriften det. Siderne gemmes 30 dage på jeres egen Home Assistant.
- **Åbn en opskrift** for at rette navn, tider, ingredienser og trin, give den 👍, 👎 eller ❤️ eller **sætte den på madplanen** på en dag, du vælger – dens varer kommer på indkøbslisten.
- Nye madplaner og forslag til at skifte en ret bruger familiens favoritter og retter, I synes om, når de passer til ugens tilbud – og aldrig dem, I ikke synes om.
- **REMA 1000's opskrifter:** søg eller bladr i REMA's egne opskrifter – populære, nyeste, *Avisopskrifter* (bygget på ugens tilbud), *Aftensmad*, *Mad for børn*, *Kødfri* og flere. Hvert kort viser tid, en cirkapris og hvor mange af varerne, der er på tilbud. Hver ingrediens er koblet til en af REMA's varer, så indkøbslisten får præcis den vare. Gem en opskrift i samlingen (med billede), eller sæt den direkte på en dag i madplanen. I madplanen kan du trykke på en ret og vælge **Vælg en REMA-opskrift** for at skifte den ud med en af REMA's.

<img src="docs/images/rema-recipes.png" alt="REMA 1000's egne opskrifter med tid, pris og hvor mange varer der er på tilbud" width="100%">

### Månedens frysermad

Under knapperne til en ny madplan kan I lave en særskilt **fryserplan** med 4 eller 5 retter til én maddag – med sine egne ønsker (*Ønsker til fryserretterne*), adskilt fra ugens. Åbn planen, og vælg portioner for hver ret, fx 16. Ingredienser og den samlede indkøbsliste regnes om fra opskriftens 4 portioner, uden familiens portionsprocent og faste ugevarer. Ris og pasta til spisedagen er ikke med i fryserindkøbet. Portionsvalget låses, når overførsel er startet eller lagerforbrug er bekræftet. Fryserplaner gemmes for sig og ændrer ikke ugens madplan eller kalenderen. Brug **Slet** i oversigten eller **Slet fryserplan** i den åbne plan; sletning bekræftes først og ændrer ikke kurven eller Spisekammerets beholdning.

### Spisekammer

Åbn **Spisekammer** i menuen (på telefonen under **Mere**, medmindre I vælger det
som genvej). Tilføj råvarer og mængder, fx *hakket oksekød, 800 g*. Lageret er fælles
for butikkerne. Nye ugeplaner og **Månedens frysermad** bruger lageret som standard;
det kan slås fra for den enkelte nye plan.

Opskrifterne beholder de fulde mængder. Under **Indkøb** vises, hvad der kommer fra
spisekammeret, og kun manglende mængder købes. Fryserplanens indkøb og lagerforbrug
beregnes igen, når portionerne ændres, uden at lageret trækkes ned.

Tryk **Retten er lavet** ved retten eller opskriften, og markér de råvarer fra
spisekammeret, I faktisk brugte. Kun de markerede mængder trækkes fra, én gang pr.
ret. **Ikke nu** ændrer intet. Fryserplanens portioner låses, når forbrug er
bekræftet eller overførsel til kurven er startet.

Planer reserverer ikke lager. Ret det, hvis råvarer bruges til andet, og kontrollér
beholdningen før næste plan. Lagerændringer gælder nye planer. Der matches forsigtigt
på råvarenavn og kompatible enheder; styk omregnes ikke til gram ved et gæt.
Ændres en opskrift efter planlægning, skal lagerforbruget rettes manuelt for den ret.

### Overrask os

<img src="docs/images/new-plan.png" alt="Ny madplan: første dag, ønsker, dage at springe over, Lav ny madplan og Overrask os" width="40%" align="right">

Ved siden af **Lav ny madplan** på forsiden: en madplan med retter, familien aldrig har fået – fra andre køkkener, med spændende smage og overraskende kombinationer, men stadig inden for jeres budget, allergier, regler og tid på hverdage.

Over knapperne vælger I første dag, skriver **ønsker til netop denne plan** og krydser de dage af, hvor I ikke spiser hjemme. Planen laves til ugen for den nyeste avis – aldrig til en uge, hvis priser ikke er ude endnu.

<br clear="right">

### Tilbud fra andre butikker

<img src="docs/images/chains.png" alt="Varer på listen, der er billigere i de andre butikker, og hvad hele kurven koster andre steder" width="100%">

Under **Indstillinger → Andre butikker** kan I vælge andre kæder, I også handler i (Netto, Lidl, føtex, Bilka, 365discount, MENY, SuperBrugsen, Kvickly, Brugsen, SPAR, Løvbjerg, Min Købmand og ABC Lavpris).

<img src="docs/images/search.png" alt="Søgning efter mælk i alle butikker: REMA's priser og de andre kæders tilbud, med den billigste pr. liter markeret" width="100%">

- **Søg i alle butikker** øverst under Indkøb: varer hos jeres egen butik og de andre butikkers tilbud, med den billigste pr. kilo, liter eller stk. markeret. Tryk på plus, så kommer varen på listen under den rigtige butik. I kan også bare skrive en vare og vælge butik.
- **Tilbud** under Indkøb viser hver butiks madtilbud, som kan søges i og sættes på listen. Jeres egen butiks avis står først.
- **Spar** under Indkøb viser, hvad der er billigere i en af dem denne uge, og hvor meget I sparer. Flyt én vare eller dem alle. En vare kan også flyttes ved at trykke på den og vælge *Køb varen i*.
- **Madplan på tværs af butikkerne:** slå *Byg madplanen på tilbud fra alle de valgte butikker* til under *Andre butikker*, så får AI'en alle kædernes tilbud og vælger ugens bedste på tværs af dem. Varer fra en anden butik kommer på den butiks egen liste under Indkøb; resten købes hos REMA som før.
- Under **Favoritter** viser det samme logo, hvilke af dine favoritvarer der er billigere andre steder den uge.
- Tilbuddene kommer fra kædernes egne tilbudsaviser på Tjek (eTilbudsavis), samme kilde som REMA's avis. En vare tæller kun som billigere, når det er samme slags vare (samme ord, fedtprocent og økologi eller ej), sammenlignet pr. kilo, liter eller stk.

### Del listen i eTilbudsavis (forsøg)

Under **Indstillinger → eTilbudsavis** logger I ind med en kode på e-mail og vælger en af jeres lister. Del listen i eTilbudsavis' app med resten af familien – de behøver ikke Home Assistant.

- **Send** under Indkøb lægger varerne på listen, hver under sin butik og tilbud med deres pris. *Alt til eTilbudsavis* sender alle butikker på én gang.
- Flueben og antal på de andre butikkers varer følger med **begge veje**. Listen læses hvert 5. minut, og når Indkøb åbnes. Det, familien selv har skrevet på den, står også på listen i Middagsro.
- Slettes eller flyttes en vare i Middagsro, forsvinder den fra listen. Købte varer og det, familien selv har skrevet på, røres ikke.
- **Fjern listen** under Indstillinger → eTilbudsavis tager den ud af Middagsro igen. Listen i eTilbudsavis bliver, som den er.
- eTilbudsavis har ingen officiel adgang til listerne, så forbindelsen kan holde op med at virke.

### Sundhed

<img src="docs/images/health.png" alt="Næring pr. aftensmad: kcal, protein, kulhydrat, fedt og kostfibre pr. dag" width="100%">

Hvordan ugens aftensmad ser ud for en voksenportion: kcal, protein, kulhydrat, fedt og kostfibre i snit og pr. dag, mod de mål, I har sat under **Indstillinger → Næring** (AI'en bliver bedt om at ramme dem, når den laver planen).

<img src="docs/images/health-advice.png" alt="Kostrådene: frugt og grønt, fisk, rødt kød og bælgfrugter ud fra indkøbslisten" width="100%">

Ud fra indkøbslisten: frugt og grønt, fisk (og fed fisk), rødt kød og bælgfrugter pr. person mod de officielle kostråd – børn tæller mindre – og hvor stor en del af kurven der har Nøglehullet, økologi- og ASC/MSC-mærker.

### Indstillinger i undermenuer

Indstillingerne er delt op i sider – madplan og uge, madbudget, familien, retter, indkøb, det AI'en skal huske, næring, andre butikker, overvågning og beskeder, Mealie og appen – hver med et kort overblik over, hvad der er valgt.

### Tilpas menuen

Åbn **Tilpas menu** ved computerens menulinje eller under **Mere** på telefonen.
Vælg sider og rækkefølge separat til computer og telefon. Telefonen viser fire
valgte genveje plus **Mere**, hvor alle øvrige sider stadig kan åbnes.
Valgene gemmes i den aktuelle browser/app på enheden. **Gendan standard** efterfulgt
af **Gem menu** gendanner de oprindelige valg.

### Lavet til køkkenet og sofaen

- **Det, du skriver, er i sikkerhed:** feltet, du skriver i, beholder fokus og tastatur, når siden opdateres – mens en plan laves, eller den anden krydser noget af.
- **Opdateret, når du kommer tilbage:** vender du tilbage til appen efter et stykke tid, hentes planen og listen igen, så en automatisk plan og den andens krydser dukker op uden et tryk.
- **Intet tryk går tabt:** tryk, mens noget er i gang, venter på tur.
- Stryg mellem fanerne på telefonen; banneret *ældre madplan* advarer, før en gammel liste sendes.

### Mealie

Er [Mealie](https://mealie.io) sat op i Home Assistant (den officielle Mealie-integration), kan madplanen arbejde sammen med den – slå det til under **Indstillinger → Mealie**:

- **Tag udgangspunkt i jeres egne opskrifter:** AI'en bruger familiens opskrifter i Mealie, når de passer til ugens tilbud og jeres regler, og finder selv på retter, når ingen passer. En ret fra Mealie beholder Mealies ingredienser og trin, og indkøbslisten følger dem. Når en ret udskiftes, foreslås jeres egne opskrifter også.
- **Gem en opskrift i Mealie:** *Gem i Mealie* på en opskrift fra madplanen gemmer den i Mealie med ingredienser, trin og tider.
- **Mealies kalender:** madplanens aftensmåltider kommer i Mealies madplan (som opskriften, når den findes i Mealie, ellers som en note) og opdateres, når en ret udskiftes eller slettes, eller en dag springes over.

Integrationen bruger Mealie-integrationens adresse og API-token, så intet skal skrives to gange.

### Kort til dashboards

<img src="docs/images/cards.png" alt="Middagsros kort på et dashboard på telefonen, lyst og mørkt: Bubble-knapper for i aften, indkøb og budget, ugen, i aften, kurven og madbudgettet" width="100%">

Middagsro har seks kort til jeres egne dashboards. De følger med integrationen – der skal ikke tilføjes en ressource eller installeres noget i HACS – og findes under **Tilføj kort** (søg på *Middagsro*), med en visuel editor. De følger Middagsro direkte: en ny plan, en sendt liste eller et konteret køb ses med det samme.

| Kort | | Bredde |
| --- | --- | --- |
| **Ugen** `custom:middagsro-week-card` | Ugens aftensmåltider på én linje, med i aften fremhævet og i syne. | Hel |
| **I aften** `custom:middagsro-tonight-card` | Aftenens ret med tid, antal personer og type, og hvad der er i morgen. | Halv |
| **I aften, stor** `custom:middagsro-tonight-large-card` | Aftenens opskrift som på siden *Opskrifter*: ingredienser og trin at krydse af, og æggeurene. | Hel |
| **Indkøb** `custom:middagsro-shopping-card` | Kurven (varer og pris), hvad der er sendt, hvad der står på REMA-listen nu, og **Send til REMA**. | Halv |
| **Økonomi** `custom:middagsro-budget-card` | Ugens madbudget: hvad der er tilbage, pr. dag, bjælken med det jævne tempo, og måneden. | Halv |
| **Bubble** `custom:middagsro-bubble-card` | I aften, indkøb eller økonomi som én [Bubble Card](https://github.com/Clooos/Bubble-Card)-knap (`show: tonight`, `shopping` eller `budget`): budgettet fylder den som en slider med tempoet markeret, indkøb har en *Send*-knap. | Én række |

**Tryk på et kort** åbner en pop-up med den side af panelet – dagens opskrift, kurven eller *Økonomi* – og **Åbn i Middagsro** går til panelet. Pop-up'en er Home Assistants egen dialog, så den ligger over alt andet (også fra en Bubble Card pop-up) og lukkes med tilbage-knappen eller ved at trække den ned på telefonen. `tap_action: panel` åbner panelet i stedet, `none` gør ingenting.

```yaml
type: custom:middagsro-bubble-card
show: shopping          # tonight (standard), shopping eller budget
name: Indkøb            # valgfrit
tap_action: popup       # popup (standard), panel eller none
```

Panelets sider har hver sin adresse: `/middagsro/plan`, `/middagsro/recipes/<dato>`, `/middagsro/shopping`, `/middagsro/budget` osv.

**Temaer.** Kortene og pop-up'en følger jeres tema uden card-mod: Home Assistants egne variabler for kort og dialoger; Bubble Cards `--bubble-*`-variabler for Bubble-kortet og pop-up'en (så den ligner jeres Bubble pop-ups); og [Theme Studio](https://github.com/Dinnsen/theme-studio)s glas-slør (`--theme-studio-card-backdrop-filter`, også på panelets egne kort), hævede flade (`--theme-studio-soft-background-color`), chip-hjørner (`--theme-studio-chip-radius`) og pop-up'ens kant og skygge.

<img src="docs/images/cards-theme-studio.png" alt="Bubble-kortene og ugen i et Theme Studio-tema, lyst og mørkt" width="100%">

### Lys og mørk tilstand

<img src="docs/images/plan-dark.jpg" alt="Madplanen i mørk tilstand" width="100%">

### App på hjemmeskærmen

Åbn `https://<din-home-assistant>/middagsro_app/app.html` i Safari eller Chrome, log ind og vælg **Del → Føj til hjemmeskærm**. Så åbner Middagsro i fuld skærm med sit ikon og dit Home Assistant-tema – også bag notch og hjemmebjælke. Træk ned for at opdatere. Linket står også under **Indstillinger** i panelet.

## Krav

- Home Assistant **2026.1** eller nyere.
- En REMA 1000-konto (samme login som på rema1000.dk og i REMA 1000-appen).
- Til madplanen: en **AI-opgave** i Home Assistant, fx fra Google Generative AI, OpenAI eller Anthropic (**Indstillinger → Enheder og tjenester → Tilføj integration**). En AI, der kun har en **samtaleagent** – fx [LiteLLM](https://www.home-assistant.io/integrations/litellm) – virker også: vælg den under panelets indstillinger. Indkøbslisten, søgning, tilbud og favoritter virker uden AI.

## Installation

### Med HACS (anbefalet)

[![Åbn dit Home Assistant og tilføj repositoriet i HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Dinnsen&repository=ha-middagsro&category=integration)

1. Tryk på knappen ovenfor, eller gå til **HACS → ⋮ → Brugerdefinerede repositories**, og tilføj `https://github.com/Dinnsen/ha-middagsro` som **Integration**.
2. Søg efter **Middagsro** i HACS, og tryk **Download**.
3. Genstart Home Assistant.

### Manuelt

1. Hent kildekoden for den nyeste version under [Releases](https://github.com/Dinnsen/ha-middagsro/releases).
2. Kopiér mappen `custom_components/middagsro` til `config/custom_components/` i Home Assistant.
3. Genstart Home Assistant.

### Opdatering fra REMA 1000-integrationen (før 1.1.0)

Fra 1.1.0 hedder integrationens id og mappe `middagsro` (før: `rema1000`). Når du har opdateret i HACS og genstartet Home Assistant:

1. Gå til **Indstillinger → Enheder og tjenester → Tilføj integration**, og vælg **Middagsro**.
2. Den finder jeres REMA 1000-opsætning – tryk **Indsend**. Madplaner, indstillinger, opskriftsamling, enhed og entiteter flyttes med; entiteterne beholder deres id'er, og I skal ikke logge ind igen.
3. Slet den gamle mappe `config/custom_components/rema1000`, hvis HACS ikke har gjort det, og genstart én gang til.

Handlingerne hedder nu `middagsro.…` (før `rema1000.…`); ret dem i jeres automatiseringer og scripts. Appens gamle adresse på hjemmeskærmen virker stadig.

## REMA 1000s robottjek: appen Middagsro login

Siden december 2026 kan REMA 1000s login bede om et tjek, som kun en browser kan klare. Middagsro kører inde i Home Assistant, der ikke har en browser, så en lille hjælper gør det: **Middagsro login** (en browser uden skærm). Kun REMA 1000 kræver den.

Middagsro bruger den kun, når loginet uden browser bliver stoppet, og gemmer REMAs session bagefter, så en genstart ikke kræver et nyt login. Beder REMA om tjekket, og mangler hjælperen, står det under **Indstillinger → Reparationer** – og det gør det også, når hjælperen skal opdateres. E-mail og adgangskode sendes til hjælperen ved hvert login og gemmes ikke der.

### Home Assistant OS (og Supervised)

1. Gå til **Indstillinger → Apps → App store → ⋮ → Repositories**, og tilføj `https://github.com/Dinnsen/ha-middagsro`.
2. Installer **Middagsro login**, og start den. Den har ingen indstillinger.

Appen taler med Middagsro over Home Assistants interne netværk og har ingen port på jeres netværk.

### Home Assistant Container

Hjælperen er en Docker-container for sig selv, `ghcr.io/dinnsen/middagsro-login` (amd64 og aarch64). Kør den på samme maskine som Home Assistant. Med Docker Compose, ved siden af Home Assistant:

```yaml
services:
  middagsro-login:
    image: ghcr.io/dinnsen/middagsro-login:latest
    container_name: middagsro-login
    restart: unless-stopped
    ports:
      - "127.0.0.1:8099:8099"
```

Eller med én kommando:

```bash
docker run -d --name middagsro-login --restart unless-stopped -p 127.0.0.1:8099:8099 ghcr.io/dinnsen/middagsro-login:latest
```

Middagsro finder den selv: på samme maskine (`http://127.0.0.1:8099`, når Home Assistant bruger `network_mode: host`) eller ved navn på samme Docker-netværk (`http://middagsro-login:8099`). Kører den et andet sted, så skriv dens adresse i **Login-hjælperens adresse (Docker)**, når I logger ind på REMA 1000 (eller under **Konfigurer igen → REMA 1000**).

- **Opdatering:** `docker compose pull middagsro-login && docker compose up -d middagsro-login` (eller `docker pull` og start containeren igen). Containere opdaterer ikke sig selv; Middagsro siger til under Reparationer, når den skal bruge en nyere hjælper.
- **Hold den på samme maskine.** E-mail og adgangskode sendes til hjælperen over almindelig HTTP. Er porten kun udgivet på `127.0.0.1`, forlader de aldrig maskinen. På en anden maskine går de ukrypteret over jeres lokalnetværk.
- **Core** (Home Assistant i et Python-miljø): samme container virker, hvis maskinen har Docker.

## Opsætning

[![Åbn dit Home Assistant og tilføj Middagsro.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=middagsro)

1. Gå til **Indstillinger → Enheder og tjenester → Tilføj integration**, og vælg **Middagsro**.
2. Vælg butik. Med **REMA 1000** logger du ind (se nedenfor) og får priser på alle varer, REMA's opskrifter og indkøbslisten i REMA-appen. Med **Bilka** kan du logge ind på BilkaToGo og sende varerne til kurven i appen (se [nedenfor](#bilka-med-bilkatogo-kurven)) – eller lade være. Vælger du en **anden butik** (Netto, føtex, Lidl, 365discount, MENY, SuperBrugsen, Kvickly, SPAR …), skal der ikke logges ind: madplanen bygges på butikkens tilbudsavis, kun tilbudsvarerne har en pris, og indkøbslisten ligger i Home Assistant (og kan også sendes til en anden to-do-liste, fx Bring!). Opsætningen viser, hvad der kun virker med REMA 1000. Butikken kan skiftes senere under **Omkonfigurér** – madplaner, opskrifter og indstillinger beholdes.
3. Med REMA 1000: log ind:

   | Felt | Beskrivelse |
   |---|---|
   | **E-mail** | Den e-mail, du logger ind på rema1000.dk og i REMA 1000-appen med. |
   | **Adgangskode** | Din REMA 1000-adgangskode. Den gemmes i Home Assistant og sendes kun til REMA 1000. |

4. Åbn **Middagsro** i sidebaren, gå til **Indstillinger**, og vælg familiens regler. Tryk så **Lav madplan**.

Integrationen logger selv ind igen, når sessionen udløber. Skifter du adgangskode, beder Home Assistant dig om den nye (**Indstillinger → Enheder og tjenester → Middagsro**). Vil du skifte e-mail eller adgangskode selv, så vælg **⋮ → Omkonfigurér** på integrationen. Du kan tilføje flere REMA 1000-konti. Hver får sine egne entiteter, og handlingerne kan rettes mod en bestemt konto; panelet viser den først tilføjede.

### Bilka med BilkaToGo-kurven

Vælg **Bilka**. Logger du ind med din Salling Group-konto (den fra BilkaToGo-appen) og vælger et Bilka-varehus, følger sortiment og priser varehuset, og **Send til BilkaToGo-kurven** lægger madplanens varer i samme kurv som i appen. Du vælger selv afhentningstid og bestiller i BilkaToGo. Lader du login-felterne være tomme, bruges Bilka uden login: priser på alle varer fra Bilka ToGo og indkøbslisten i Home Assistant.

- **Varehuset i appen:** Middagsro sætter det valgte varehus som aktivt afhentningssted i BilkaToGo-appen, når Home Assistant starter, og før den ændrer i kurven. Har du valgt et andet varehus i appen, bliver det skiftet tilbage. En kurv sat til **hjemlevering** flyttes aldrig til afhentning: så følger priserne jeres adresse. Vil du handle et andet sted, så skift varehus under **⋮ → Omkonfigurér**.
- **Login:** efter første login gemmer Middagsro BilkaToGo's login-token i stedet for dit kodeord (Nemlig.com: dens login-cookie). Afslutter butikken sessionen, beder Home Assistant om kodeordet igen.
- **Hvad koster kurven andre steder** (*Indkøb → Spar*): samme slags og mængde som på jeres liste, fundet efter de samme regler som madplanens varer – laksefilet mod laksefilet, økologisk mod økologisk. Det, en butik ikke har, står for sig med prisen hos jer. Med login kommer levering, pakkegebyrer og minimumskøb fra jeres egen kurv, og for Nemlig.com den billigste ledige leveringstid.
- Fundne varer sendes til kurven; ingredienser uden et sikkert match bliver i Middagsro og vises for sig, så du kan vælge en vare og sende resten senere. Kurven kan ikke afkrydses som en indkøbsliste.
- Overførsler har gemte kvitteringer og tjekkes i kurven, så gentagne tryk og forsøg efter timeout ikke lægger samme vare ind to gange. **Genskab seneste kurv** er et bevidst nyt forsøg og kan lægge varerne ind igen.
- En Bilka-opsætning uden login kan få login under **⋮ → Omkonfigurér → Bilka**; madplaner og opskrifter beholdes. Forbindelsen er uofficiel og kan kræve tilpasning, hvis Bilka ændrer webshoppen.

## Indstillinger i panelet

<img src="docs/images/settings.jpg" alt="Indstillingerne, delt op i sider med et kort overblik hver" width="100%">

Indstillingerne gælder hver gang, en madplan laves, og gemmes pr. REMA 1000-konto.

| Indstilling | Hvad den gør | Standard |
|---|---|---|
| **AI til madplanen** | Hvilken AI-opgave der laver planen – eller en samtaleagent til en AI uden AI-opgaver (LiteLLM); den bliver bedt om at svare i JSON. *Home Assistants standard* bruger den AI-opgave, der er valgt under AI-indstillingerne. | Standard |
| **Madplanen starter / der handles ind** | Ugedagen, planen starter på. Tilbudsavisen gælder fra søndag. | Søndag |
| **Antal dage** | 1–14 dage. | 7 |
| **Budget** | Hele indkøbslisten i kr. Over budget prøver AI'en én gang mere. | 500 |
| **Økologi** | *Udelukkende økologi*, *Foretræk økologi* (hvis højst x % dyrere end den billigste) eller *Ligeglad*. | Foretræk, 20 % |
| **Æg** | Skrabeæg, mindst frilandsæg eller kun økologiske æg. | Skrabeæg |
| **Mælk / frugt og grønt skal være økologisk** | Krav, der gælder uanset pris. | Fra |
| **Undgå** | Kød, svinekød, oksekød, fisk, skaldyr, animalske produkter (vegansk), stærk mad – og fritekst. | – |
| **Allergier** | De 14 allergener fra EU's liste (gluten, laktose, mælkeprotein, æg, nødder, jordnødder, soja, sesam, selleri, sennep, fisk, krebsdyr, bløddyr, lupin, sulfitter) – og fritekst. En vare, der plejer at have det i, købes ikke uden jeres ja; en, der måske har det, får "Læs på pakken". Middagsro læser varens navn og, for REMA's varer, REMA's ingrediensliste. Læs altid på pakken. | – |
| **Familien** | Voksne og børn med alder og køn, så mængderne passer. | 2 voksne, 2 børn |
| **Vegetarretter** | Mindst og højst antal pr. plan. | 0–1 |
| **Restedage** | Dage, hvor der spises rester fra dagen før. En fast dag med rester (fx torsdag) tæller med. | 2 |
| **Maks. minutter på hverdage** | Den tid, en ret højst må tage mandag–fredag. | 30 |
| **Ingen gentagelse** | Antal uger, før en ret må komme igen. | 3 |
| **Faste dage** | Fx *Rugbrødsdag* om onsdagen. | Torsdag: rugbrød |
| **Ønsker til maden** | Fritekst til AI'en. | Sund og børnevenlig |
| **Basisvarer** | Det, I altid har, og som ikke købes (salt, olie, mel …). | Salt, peber, olie m.m. |
| **Faste varer hver uge** | Søg i REMA's sortiment, og vælg en vare (eller skriv fritekst), som altid kommer på listen. Kan sættes til ikke at sende en fast vare, der allerede står på REMA-listen (og ikke er købt). | – |
| **Vi handler også sidst på ugen** | Nogle tilbud gælder først fra torsdag. Slået fra bruger madplanen kun tilbud, der gælder på indkøbsdagen. Slået til må de bruges i retter fra den dag; indkøbslisten deles i indkøbsdagen og torsdag, der sendes hver for sig. | Fra |
| **Automatik** | Lav næste uges plan automatisk, når den nye avis udkommer, og send den evt. til REMA-listen. Den sendes kl. 02 på indkøbsdagen (torsdagsvarerne kl. 02 torsdag), når REMA har ugens varer og priser. | Fra |
| **Det skal AI'en huske** | Faste punkter til alle madplaner, fx "altid frisk broccoli til laks". Også på forsiden, skrevet eller dikteret. | – |
| **Næring** | Mål pr. aftensmad for en voksen: kcal og fordeling af protein, kulhydrat og fedt. | Fra |
| **Andre butikker** | De kæder, I også handler i – deres tilbud, priser og indkøbslister. | – |
| **eTilbudsavis** | Send indkøbslisten til en liste, der kan deles med familien. | Fra |
| **Overvågning og beskeder** | Hvor der gives besked, når noget overvåget kommer på tilbud: telefonen (Companion-appen) eller Home Assistant. Madbudgettets besked ved 80 % kommer samme sted. | Fra |
| **Mealie** | Brug familiens opskrifter i Mealie, gem opskrifter dér og fyld Mealies madplan. | Fra |
| **Madbudget** | Det faste beløb til mad pr. måned (0 = slået fra). Med det er en plans budget det, der er tilbage af dens uge, og *Budget* ovenfor bruges ikke. Eventuelt besked ved 80 % af ugen. | Fra |
| **Familiens favoritter** | Retter med hyppighed. | – |
| **Retter familien ikke kan lide** | Kommer aldrig på planen. | – |

## Entiteter

Hver REMA 1000-konto bliver en tjeneste med disse entiteter:

| Entitet | Type | Beskrivelse |
|---|---|---|
| **Indkøbsliste** | `todo` | Din primære REMA-liste – den, der vises i appen. Tilføj, kryds af, ret antal og slet; ændringer vises i appen og omvendt. Det, du tilføjer (også via Assist), matches med en REMA-vare; skriv `3 x mælk` for 3 stk. Findes der ingen sikker vare, tilføjes det som tekst. |
| **Tilføj vare** | `text` | Skriv fx `letmælk`, `2 x rugbrød` eller `tre poser chips`. Varen matches og lægges på listen, og feltet tømmes bagefter. Attributterne viser, hvad der blev tilføjet. |
| **Madplan** | `sensor` | Status for madplanen (*Ingen plan*, *Laves*, *Klar*, *Sendt til indkøbsliste*, *Fejl*). Attributter: titel, start- og slutdato, pris, budget, over budget og aftensmaden pr. dag. |
| **Dagens ret** | `sensor` | Dagens aftensmad. Attributter: type, rester, portioner, tid, ingredienser, antal trin, tip og morgendagens ret. |
| **Indkøbsliste i alt** | `sensor` (kr.) | Anslået pris for det, der mangler at blive købt. Attributter: antal varer og varer uden pris. |
| **Aktuel tilbudsavis** / **Næste tilbudsavis** | `sensor` (tidspunkt) | Hvornår avisen gælder til / fra. Attributter: avisens navn, antal tilbud og hvornår integrationen første gang så næste uges avis. |
| **Madbudget tilbage denne uge** / **brugt denne måned** / **prognose for måneden** | `sensor` (DKK) | Madbudgettets tal (utilgængelige uden et månedligt budget). Ugens sensor har ugens start, slut, til rådighed, brugt, overført, planlagt og pr. dag som attributter. |
| **Madplan** | `calendar` | Hver dags aftensmad som en begivenhed med tid og ingredienser. |
| **Lav madplan** | `button` | Laver en ny plan med indstillingerne fra panelet. |
| **Send madplan til indkøbsliste** | `button` | Sender den nyeste plan til REMA-listen. |

## Handlinger

| Handling | Beskrivelse | Felter |
|---|---|---|
| `middagsro.search_products` | Søg i REMA 1000's sortiment med pris, tilbud og økologi. Giver et svar. | `query` (påkrævet), `limit` (1–100, standard 10), `config_entry_id` |
| `middagsro.get_offers` | Alle tilbud i den aktuelle eller næste tilbudsavis. Giver et svar. | `catalog` (`current` eller `upcoming`), `config_entry_id` |
| `middagsro.add_items` | Tilføj varer (REMA-varenummer eller fritekst) til REMA-listen. | `items` (påkrævet, liste med `product_id` eller `name` og evt. `amount`), `config_entry_id` |
| `middagsro.generate_meal_plan` | Lav en madplan i baggrunden. | `start_date`, `send` (send listen, når planen er klar), `config_entry_id` |
| `middagsro.send_meal_plan` | Send en madplans indkøbsliste til REMA-listen. | `plan_id` (tom = nyeste), `part` (`main` = indkøbsdagen, `late` = torsdagsvarerne, `all`; standard `main`), `config_entry_id` |
| `middagsro.register_purchase` | Kontér et køb på madbudgettet. Svarer med, hvad der er tilbage af ugen, og månedens prognose. | `amount` (påkrævet), `store` (et navn som *REMA 1000 Valby* eller *Netto*; standard REMA 1000), `date` (standard i dag), `note`, `config_entry_id` |

`config_entry_id` skal kun udfyldes, hvis du har flere REMA 1000-konti.

## Eksempler

**Tilføj varer fra en automatisering:**

```yaml
action: middagsro.add_items
data:
  items:
    - product_id: 20494
      amount: 2
    - name: Opvasketabs
```

**Søg efter en vare og brug svaret:**

```yaml
action: middagsro.search_products
data:
  query: letmælk
  limit: 5
response_variable: result
```

**Få besked, når næste uges tilbudsavis er ude:**

```yaml
triggers:
  - trigger: state
    entity_id: sensor.middagsro_naeste_tilbudsavis  # dit id for Næste tilbudsavis
    from: unknown
actions:
  - action: notify.mobile_app_din_telefon
    data:
      message: "Næste uges REMA-avis er ude – tid til en ny madplan."
```

**Lav og send madplanen lørdag morgen:**

```yaml
triggers:
  - trigger: time
    at: "08:00:00"
conditions:
  - condition: time
    weekday: sat
actions:
  - action: middagsro.generate_meal_plan
    data:
      send: true
```

**Med stemmen:** Sig *"Tilføj mælk til indkøbslisten"* til Assist (eller Siri via Home Assistant-appen), hvis **Indkøbsliste** er delt med Assist. Varen matches med en REMA-vare og vises i REMA 1000-appen.

**På et dashboard:** Vis **Dagens ret** i et felt-kort, **Indkøbsliste** i et to-do-kort og **Madplan**-kalenderen i et kalenderkort.

Entitets-id'erne afhænger af kontoens navn; find dem under **Indstillinger → Enheder og tjenester → Middagsro**. Installationer fra før 1.0.0 beholder deres `rema_1000_…`-id'er; nye får `middagsro_…`.

## Sådan virker det

- **Indkøbslisten** hentes fra REMA 1000 hvert **2. minut**, så ændringer i appen hurtigt ses i Home Assistant. Ændringer fra Home Assistant sendes med det samme.
- **Tilbudsaviserne** (aktuel og næste uge) hentes hvert **3. time** fra Tjek, som REMA 1000 bruger til sin avis.
- Madplanens priser er dem, der gælder på planens første dag, så en plan for næste uge bruger næste uges priser og tilbud. REMA's priser for en uge slutter før avisen gør; indtil ugen skifter søndag, gælder ugens priser stadig.
- **Madplanen** laves kun, når du beder om det (eller automatisk, når næste uges avis udkommer, hvis det er slået til). Den tager typisk 1–2 minutter: AI'en lægger planen, integrationen finder og prissætter varerne efter jeres regler, og til sidst skrives opskrifterne.
- Planer, indstillinger og favoritretter gemmes i Home Assistant og er med i backuppen.
- Mister integrationen forbindelsen til REMA 1000, bliver entiteterne utilgængelige og kommer igen af sig selv. Er login ugyldigt, beder Home Assistant dig om at logge ind igen.

## Kendte begrænsninger

- REMA 1000 bruger kontoens **primære** indkøbsliste i Danmark. BilkaToGo bruger kurven for det valgte varehus.
- Priserne er REMA's webpriser og kan afvige fra butikken. Tilbud uden for avisen (fx lokale tilbud i butikken) kendes ikke.
- Nogle ingredienser har ingen sikker REMA-vare (fx friske krydderurter). De kommer på listen som tekst og tæller ikke med i prisen.
- AI'en kan tage fejl. Tjek opskrifter og allergener, før I laver maden.
- Integrationen bruger ikke-offentlige kald og kan holde op med at virke, hvis REMA 1000 ændrer deres side.

## Fejlfinding

- **"Madplanen kunne ikke laves":** Tjek, at der er en AI-opgave i Home Assistant, og at den er valgt (eller at der er valgt en standard) under panelets **Indstillinger**. Mangler den, står der også en besked under **Indstillinger → Reparationer**. Svarer AI'en for langt eller ikke i det rigtige format, så prøv igen – eller vælg en anden model.
- **Login virker ikke:** Prøv at logge ind på rema1000.dk med samme e-mail og adgangskode. Brug **Omkonfigurér** på integrationen, hvis du har skiftet adgangskode.
- **Listen opdateres ikke i appen:** Træk ned i REMA 1000-appen for at opdatere. Home Assistant henter listen hvert 2. minut.
- **Panelet viser en gammel version efter en opdatering:** Genindlæs siden (på telefonen: luk og åbn appen).
- **Debug-log:** Gå til integrationen, og vælg **Aktivér debuglogning**. Gentag fejlen, og slå det fra igen for at hente loggen. Adgangskoden logges aldrig.
- **Diagnostik:** Vælg **⋮ → Hent diagnostik** på integrationen. E-mail, adgangskode, tokens og andre personlige oplysninger fjernes, før filen gemmes.

Opret gerne et [issue](https://github.com/Dinnsen/ha-middagsro/issues) med diagnostikfilen og en beskrivelse.

## Fjern integrationen

1. Gå til **Indstillinger → Enheder og tjenester → Middagsro**, vælg **⋮ → Slet** for hver konto. Panelet forsvinder, når den sidste konto er slettet. Din liste i REMA 1000-appen røres ikke.
2. Installeret med HACS: åbn **Middagsro** i HACS, og vælg **⋮ → Fjern**. Manuelt: slet mappen `config/custom_components/middagsro`.
3. Genstart Home Assistant.

## Privatliv

Loginoplysninger gemmes i Home Assistant og bruges til den valgte butiks logintjeneste.
Til madplanlægning sendes indstillinger, tilbud, favoritretter, ønsker og tidligere
retter til den valgte AI-tjeneste. Bruges Spisekammeret, medsendes også råvarenavne
og mængder. Login og e-mail sendes ikke til AI'en. Forbindes
eTilbudsavis, gemmes e-mail og login-token i Home Assistant, og de sendte varer
sendes til eTilbudsavis. Menuvalget gemmes lokalt i browseren.

## Støt projektet

Kan du lide Middagsro, kan du [give mig en kop kaffe](https://buymeacoffee.com/dinnsen).

## Licens

[MIT](LICENSE) © Christian Dinnsen. REMA 1000 og REMA 1000-logoet tilhører REMA 1000. Integrationen er ikke lavet af eller godkendt af REMA 1000 eller de andre kæder; deres navne og logoer bruges kun til at vise deres tilbud.
