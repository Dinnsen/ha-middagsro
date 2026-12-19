"""The words an ingredient and a shop's label are made of, reviewed by hand.

Danish writes things together ("kyllingebrystfilet") and shops shorten them ("KYL.
LÅRFILET"), so two names can only be compared by their parts. :func:`parts` takes a text
apart into the parts below: "Kyllingebryst i tern" is kylling + bryst + tern, "YMERDRYS"
ymer + drys (so not ymer), and "hvidløg" is one part (so not løg). A word the table
doesn't know is a part of its own: it must then be said the same way on both sides.

What the parts mean for a purchase is decided in gate.py, nowhere else. A fix for a name
that is read wrongly is a line here. Everything is pure: no Home Assistant, no network.
"""

from __future__ import annotations

from functools import lru_cache
import re

from .letters import fold, fold_pattern

# One part to a line: its name, then the other ways it is written (the ordinary endings
# -e, -r, -er, -en, -et, -ne, -erne, -s ... are read by themselves).
#
# What a thing is. One that is written together but is its own thing is listed, so it is
# never taken apart (jordbær is no bær of jord, hvidløg is not white onion).
_THINGS = """
kylling kyllinge kyl kyllingen chicken
høne høns hønse hønse
and
andebryststeg
kalkun turkey
gås gåse gæs
okse oksekøds oksekøds ungkvæg kødkvæg ungokse beef okses
gris svin svine grise frilandsgris pork griseri skinkekød
kalv kalve
lam lamme lammet
vildsvin
hjort dådyr
kanin
kød
fars
bacon
skinke
parma
serrano
prosciutto
pancetta
bresaola
hamburgerryg
spegepølse
salami
chorizo
pepperoni
pølse
bayonne bayonneskinke
medister
frikadelle frikadeller
kødbolle kødboller
delle deller
karbonade
hakkebøf hakkebøffer hakkedreng
kebab
postej
leverpostej
pate
lever leveren
hjerte
nyre
rullepølse
sylte
flæsk stegeflæsk
flæskesvær svær
laks lakse
ørred
torsk torske
sej
mørksej mørksejfilet
rødspætte
kuller
kulmule
helleflynder
hellefisk
havkat
hoki
pangasius
fisk fiske
tun tunfisk tuna
makrel
sild
sardin
ansjos
kippers kipper
stenbider
rogn
kaviar
reje
krebs krebse krebsehaler
hummer
jomfruhummer
krabbe
surimi
musling blåmusling
kammusling
østers
blæksprutte
fiskeolie
æg ægget æggene slotsæg egg eggs
æggehvide
æggeblomme
mælk milk
letmælk
sødmælk
skummetmælk
minimælk
kærnemælk
kokosmælk kokosmelk cocosmælk kokosnøddemælk
kokosfløde
tykmælk
ymer
fløde
piskefløde
cremefraiche
yoghurt yogurt yoghurten jogurt
skyr
kvark
smør
kærgården
margarine
fedtstof stegemargarine
ost oste osten
flødeost
smøreost
hytteost
rygeost
skimmelost
parmesan parmesanost
pecorino
mozzarella mozarella mozzerella
feta salatost fetaost
cheddar
emmentaler
gouda
havarti
danbo
samsøost
gruyere
brie
camembert
gorgonzola
manchego
halloumi grillost
ricotta
mascarpone
burrata
gedeost gede
fromage
løg løgene onion onions
rødløg rødløj
hvidløg hvidløk hvidlog garlic
forårsløg springløg
skalotteløg skalotte
perleløg
ramsløg
ristetløg
porre
purløg
kartoffel kart kartofler kartoflerne
bagekartoffel bagekartofler
aspargeskartoffel
sødkartoffel
kartoffelmos
flødekartoffel
gulerod guler gulerøder gulerødder gulerodder
minigulerod snackgulerod babygulerod
pastinak pastinakker
persillerod
selleri
rødbede
bladbede
jordskok jordskokker
majroe
radise
peberrod
kålrabi
glaskål
rodfrugt
hvidkål
rødkål
spidskål
blomkål
grønkål kale
rosenkål
savoykål
kinakål
palmekål
langkål
kål
pakchoi
broccoli brocolli broccolini
spinat spinach
rucola ruccola rucolasalat
salat salater
iceberg
hjertesalat hjertesalater
romaine romana
feldsalat
julesalat
radicchio
lollo
ærteskud
spire
agurk
asie asier
cornichon cornichoner
tomat tomatoes tomato
cherrytomat
blommetomat
bøftomat
peberfrugt peberfrugter
snackpeber
spidspeber spidspebre
jalapeno jalapenjo
chili chilifrugt chilier chilli chile
squash squashes zucchini courgette zuchini
aubergine
græskar
hokkaido hokaido
butternut
champignon markchampignon champingon champinion champignoner
portobello
shiitake shitake
kantarel
østershat
svamp svampe
majs corn
babymajs
majskolbe
popcorn popkorn
ært ærter ærte
sukkerært
bønne bønner
hestebønne
sojabønne edamame
kidneybønne
butterbønne
kikært kikærter kikærte
linse linser
avocado avokado
oliven
kapers
artiskok artiskokker artiskokhjerter
asparges aspargs aspargesser
fennikel
ingefær
citrongræs
galanga galangarod
limeblad kaffirblad kaffirlimeblad
gurkemeje turmeric
bambusskud
vandkastanje
tang nori tangplader
citron citroner citrøn lemon
lime limefrugt
appelsin
blodappelsin
mandarin clementin klementin
grapefrugt
æble madæble madæbler spiseæble
pære
banan
ananas
mango
papaya
kiwi
melon
vandmelon
honningmelon
drue vindrue
blomme
fersken
nektarin
abrikos
kirsebær
granatæble
passionsfrugt
figen figner
daddel dadler
svesker sveske
rosin
tranebær
jordbær
hindbær
blåbær
brombær
solbær
ribs
hyben
hyldeblomst hyld
rabarber
tyttebær
multebær
bær
frugt
grøntsag grønsag grønt
urt urter
krydderurt
persille
basilikum basillikum
koriander
dild
timian
rosmarin rosmarien
oregano
mynte pebermynte
salvie
estragon
merian
kørvel
citronmelisse
karse
laurbær laurbærblad laurbærblade
pasta
spaghetti spagetti spagettini spaghettini
penne
skrue fusilli skruer fussili
farfalle
makaroni
tagliatelle
tagliolini
fettuccine fettucine
linguine
pappardelle
rigatoni
orzo
tortellini
tortelloni
ravioli
gnocchi
cannelloni
lasagne lasagnette
ris rice
risotto arborio
nudel nudler noodles noodle
risnudel
cupnudel kopnudel kopnudler cupnudler
gyoza
bulgur
couscous
perlecouscous
quinoa
perlebyg
byg
spelt
hirse
boghvede
polenta
brød bread
rugbrød rugbrødet
franskbrød
toast toastbrød
knækbrød
madbrød
fladbrød
hvidløgsbrød
hotdogbrød pølsebrød
pita pitabrød
naan naanbrød
focaccia foccacia
ciabatta
baguette flute flutes baguetter minibaguette
croissant
bolle boller
burger
brioche
tortilla madpandekage tortillawrap
wrap wraps
tacoskal
taco tacos
nacho
pizza
pandekage
dej
tærte tærtedejs
butterdej
mørdej
filodej
gærdej
pizzabund tærtebund lagkagebund pizzabunde
tartelet
crouton crutoner
rasp
panko
brødkrumme
mel flour
hvede
rug
mandelmel
melis flormelis
havre
havregryn havre-gryn solgryn
havregrynskugle
gryn
mysli müsli
granola
cornflakes
klid
sukker
farin
sirup
honning hverdagshonning akaciehonning blomsterhonning
ahornsirup
jævner
majsstivelse maizena
kartoffelmel
husblas
gelatine
melatin
gær
tørgær
bagepulver
natron
vanilje vanille vanilla vaniglia
marcipan
nougat
chokolade choko choc
kakao
nutella
kokos cocos
peanut jordnød peanuts jordnødder
peanutbutter jordnøddesmør
mandel mandler
cashew
valnød valnødde
hasselnød hasselnødde
pistacie
pekannød
paranød
pinjekerne pinjekerner
solsikkekerne solsikke
græskarkerne græskarkerner
nød nødder nødde
kerne kerner
udon
ramen
wok wokmix wokblanding wokgrøntsag wokgrøntsager
haricot
drueagurk
sesam sesamfrø
hørfrø
chiafrø chia
birkes
husk
frø
olie
olivenolie
rapsolie
solsikkeolie
vindruekerneolie
sesamolie
trøffelolie
kokosolie
majsolie
olieblanding
eddike
balsamico balsamicoeddike
syltelage
salt
peber
peberkorn
paprika
karry curry
garam
masala
tikka
tandoori
spidskommen kummin cumin
kommen
kanel
kardemomme kardamomme
nellike nelliker
muskatnød muskat
allehånde
stjerneanis
anis
safran
cayennepeber cayenne
citronpeber
røgsalt
purløgsalt
sennepsfrø sennepskorn
fennikelfrø
bukkehorn
krydderi krydderier kryderi
harissa
sambal
sriracha
tabasco
chiliolie
hvidløgsolie
hvidløgspulver
sauce sovs sovse
soja soya soy
passata
pålæg
flødeskum
skovbær
middagsmad middag middags
foret
sojasauce
fiskesauce
østerssauce
sweetchili
hoisin
teriyaki
worcestershire worchester worcester worcestersauce
bearnaise
hollandaise
bechamel
mornay
pesto
karrypasta
tomatpure
misopasta miso
tahin tahini
hummus
tzatziki
guacamole
salsa
relish
ketchup
sennep
dijon
mayonnaise mayo mayonaise
remoulade
aioli
dressing
dip
chutney
marmelade syltetøj
gele
bouillon bouilion boullion bouillon
pulversauce
suppe
kulør madkulør
tofu
tempeh
seitan
falafel
plantefars plantehak
vin
hvidvin
rødvin
rosevin
portvin
øl pilsner hvidtøl
cider
sodavand cola squashsodavand
vand danskvand
juice
saft
most
drik
kaffe
te
is flødeis
sorbet
kage
kiks
småkage cookies
brunkage
pebernød
klejne
æbleskive
vafler vaffel
chips
snack
slik
bar bars
dessert
risengrød
grød
risalamande
budding
kattemad kattefoder hundefoder hundemad foder
forårsrulle
fiskepind
fiskefrikadelle
fiskebolle
nugget nuggets
sandwich sandwichskinke
shot
smoothie
"""
# How a thing is cut, kept, made or which one it is. It must be on the label when the
# list says it, and a label that says it without being asked is another thing, unless
# gate.py says it is the usual one.
_FORMS = """
hel hele whole
halv halve
kvart
bryst
inderfilet
filet fileter filetter filetterne
lår
overlår
underlår
lårsteak
vinge vinger
skank
mørbrad
kotelet koteletter
nakke
kam
bov
klump
tykkam
højreb
tyksteg
tyndsteg
filetbøf
entrecote ribeye
culotte
cuvette
steak steaks
bøf bøffer
steg
grydesteg
schnitzel
spareribs ribben
loin
ryg
side sider
portion portioner stykke stykker
skive skiver skiveskåret skiveskåren slice sliced skåret skåren
tern terning terninger cubes
strimmel strimler strimlet
båd både
ring ringe
blad blade
stang stænger stang
stilk
spyd
hakket hakkede hakketkød hakk
revet revne
snittet snittede
finthakket
moset mos
konfiteret confiteret confiterede
bredbladet
krus
fuldfed
hoved hoveder hovedet
skal skaller
pureret
kogt kogte
stegt stegte
grillet grillede
ristet ristede
bagt bagte
indbagt
færdigstegt
røget røgede rgt koldrøget
varmrøget varmrøgede
gravad gravet gravede
saltet saltede
usaltet usaltede
marineret marinerede marin
krydret krydrede
paneret panerede
farseret farserede
fyldt fyldte
syltet syltede
tørret tørrede
soltørret soltørrede
lufttørret
frossen frosne frosset frozne dybfrossen dybfrosne dybfrost frost frys
fersk ferske frisk friske friskt fresh
dåse dåser dåsen
glas glasset
lage
tomatsovs
spinatfyld
rød røde rødt rosso
grøn grønne verde genovese
gul gule gult
orange
hvid hvide hvidt
sort sorte black
brun brune
blå
lys lyse
mørk mørke mørkt
fuldkorn fuldk
grov grove groft grovvalsede grovvalset
fin fine fint finvalsede finvalset
surdej surdejs
jasmin
basmati
parboiled
vild vilde
sushi
poke
kogepose
risottoris
grødris
brudt
splitlinse split
beluga
madras
thai
italiensk
græsk
tyrkisk
spansk
fransk
tysk
mexicansk
asiatisk
japansk
naturel natural naturelle
neutral smagsneutral
let lette light
mager magre magert fedtfattig fedtreduceret
sød søde sødt sweet
stærk stærke hot spicy
mild milde mildt
sur
bitter
mini
baby
lille små
stor store kæmpe ekstrastor
ny nye
knold
bred brede
tynd tynde
tyk tykke
lang lange
instant cup kop
pulver
flydende
granuleret
stødt stødte
flage flager
knust knuste
pasteuriseret pasteurisered pasteuriserede
fermenteret
laktosefri lactofree laktosefrit
glutenfri glutenfrit glutenfrie
mælkefri
æggefri
nøddefri
sukkerfri
alkoholfri
vegansk veganske vegan vegana
vegetarisk vegetar vegetariske veggie
plantebaseret plantebaserede plante
skrabe
friland frilands
smørbar
blanding mix blandet blandede
barbecue
ovnklar ovnklare
pulled
drys
topping
smag
creme cremet
koncentreret koncentrat
tilsmagt
speciel
jul jule juleudgave
skind
klar
lager
løs løse
moden modne
skrælle
tiger
vannamei
grønlandsk grønlandske grøndlandsk grøndlandske
rå
pillet pillede
grill
hotdog
wiener
bayersk bayerske
frankfurter frankfurt
cocktail
party
langtidsholdbar
kold koldt kolde
koldpresset
hård hårde hård
blød blødt bløde
gratin gratinering
madlavning madlavnings madfløde
rør
torpedo
perle
kandis
hugget
muscovado
san
mulligatawny
ubehandlet ubehandlede usprøjtet usprøjtede uvokset uvoksede
kondenseret kondenserede
inddampet
karamelliseret karamelliserede
udenkerner
udensukker
udensalt
udenskind
udenben
"""
# Says nothing about what is bought, on either side.
_PLAIN = """
og & med af til fra ved på pa paa den det de der som i en et for the fx eks feks osv mv pr à per om om
rema original originale classic classico klassisk klassiske traditionel ægte real premium luksus finest kvalitet special
økologisk økologiske øko oeko organic eco ø dansk danske danmark kl klasse land varen se spanien italien holland frankrig marokko
egypten tyskland brasilien colombia grækenland iran peru costa rica israel sydafrika kenya polen belgien chile mexico sverige norge
norsk svensk udenlandsk udenlandske hollandsk
stk gr gram kg ltr liter ltr. ml cl dl g l cm mm pk pak pakke pakker ps pose poser bk bakke bakker net bdt bundt bundter spand
bæger bægre tube tuber flaske flasker fl brik karton rulle ruller potte pot pt portionspose æske æsker
fedt vægt drænet str m s xl xxl medium størrelse ca cirka uspec
uden u selv vej super harboe royal gala pink lady elstar fuji jonagold granny smith discovery ingrid marie golden delicious braeburn kanzi cox conference cavendish hass melody folva ditta sava løsvægt vasket vaskede spiseklar stenfri stenfrie
hjerte hjerter dyrevelfærd farm gård naturlig naturligt nem nemme hurtig god gode bedste bedst hverdags
"""
# Only how a recipe says it: what to do at home, when, how much and for what.
_HOME = """
gerne evt eventuelt valgfri valgfrit valgfrie kan udelades undlades ekstra lidt lidt. mere godt ca cirka mængde efter smag behov
nogle par stort stor store lille små mellemstor mellemstore mellem halv halve hel hele kvart kvarte
fritering friture panering
fed stængel stængler kvist kviste stilk stilke blad blade nip knivspids dusk duske håndfuld håndfulde tsk spsk teske spiseske dåse glas
kop kopper stykker stk
finthakket finthakkede groft grofthakket grofthakkede hakket hakkede fint fintsnittet fintsnittede snittet snittede skåret skårne
skiveskåret fintrevet fintrevne friskrevet groftrevet groftrevne revet revne finrevet finrevne finhakket finhakkede strimlet strimlede
fintstrimlet fintstrimlede tynde tykke små fine grove tern både ringe skiver strimler stave buketter kvarte halve halver halveret
halverede presset pressede pillet pillede skrællet skrællede renset rensede skyllet skyllede skyllede drænet drænede afdryppet
afdryppede afkølet afkølede kogt kogte kolde kold lun lunt lunken lunkent smeltet smeltede blødt blød blødgjort stuetempereret
stuetemperatur pisket piskede sammenpisket sammenpiskede optøet optøede udblødt udblødte ristet ristede knust knuste hakk mast most
friskpresset friskpressede friskkværnet friskkværnede friskkværn kværnet kværnede nykværnet friskstødt friskhakket friskhakkede
moden modne saften saft skallen skal revetskal herfra heraf stilken midten kerner kernehus toppen top udkernet udkernede
pynt pynte servering serveringen stegning stege stegningen pensling pensle pande panden gryde gryden kogning dagen før daggammelt
daggammel smøring forme form formen ovnen grillen retten topping drys drysse dryppe anretning garniture garnering tilbehør
anden andet andre lignende eventuel din dit dine yndlings favorit deres jeres hjemmelavet hjemmelavede købt
banket flad flade afpudset afpudsede udbenet trimmet delt delte parteret langs skrå halvskiver halvmåner
almindelig almindelige alm vægt ialt i alt samlet cm mm a gange x portion portioner person personer pers
rest rester resterende overskud plus minus cirka uspec nye ny dags knækket knækkede baseret god gode dejlig dejlige lækker lækkert frisk friskt friske fersk ferske
sprød sprøde tyndt skive både lange fine rigeligt rigelig stang stænger bladene stilkene kernerne med uden skind ben sten kerne
dampet dampede blendet blendede tilberedt tilberedte ribbet ribbede madpakke madpakken madpakker skole børn børnene aftensmad middag middagen overfladebehandlet vokset max maks maksimalt højst under kugle kugler smuldret smuldrede færdig færdige færdiglavet frisklavet mundrette mundret skræl skrællen krumme krummer plukket plukkede fintplukket strimlede grofte snittes opskåret opskårne spiralskåret ristes koges steges bages klip klippet klippede revet tilsmagning dyppelse garnish kvarter kvarterede halvt sammenkogt kogende kold koldt nypresset nykogt nykogte svitset svitsede blancheret blancherede marv marven hinde hinder sener fedtkant fedtkanten rodende rodenden yderste blade
"""
# Who makes it: never what it is. (One that is the thing itself, as Nutella, is a thing.)
_BRANDS = """
rema1000 arla karolines køkken lurpak thise løgismose gram slot grøn balance änglamark xtra coop salling budget levevis first price
princip vores premieur nemlig basic gestus castus danmælk øllingegaard naturmælk them mammen cheasy klovborg kloster høng riberhus
lillebror ambrosi galbani zanetti president président thessalia antos olivanos knorr maggi toro tørsleffs amo valsemøllen finax
kohberg schulstad hatting hattings pågen wasa sigdal ota quaker barilla rummo garofalo dececco cecco buitoni cucina di maria modena
temporin pastificio rana pastella casa del mulino beauvais graasten k bähncke heinz hellmann hellmanns s samsø sanderumgaard lammefjorden
lammefjords stevns tulip gøl steff houlberg langelænder den grønne slagter slagteren crown danish cp aalbæk frilands hanegal
rokkedahl løgismose taga stjernet pålækker royal greenland glyngøre amanda fiskemandens lykkeberg bornholms ocean run agustson munkebo
elvira rossini skagen food food with you levantine inspiring santa maria tex mex old el paso blue dragon kikkoman spice spiceup go tan
panda expressen mutti cirio taste nature pomodoro pelati rodolfi zelected foods alexos hipp svansø fynbo hyggeli vendelbo den gamle fabrik
jakobsens honningbien dansukker dan odense marabou ritter toms anthon berg lindt easis odense naturli oatly alpro plantekøkkenet herbivora
bertolli farchioni casolare borges filippo berio bornholmsk vallø urtekram nordic sugar naturens lækkerier bonduelle frigodan ardo
humlum danrolles mou daloon findus dr oetker dava pirkka samba selected selection skylight vitacress stella vemondo milbona kania pilos
dulano kohler italiamo deluxe favorina belbake freeway parkside chef select harvest basket vitasia baresa solevita alesto crownfield
iglo gourmet grand danois dan cake karen volf bisca tivoli carlsens osti savo kløver løsvægt rigate durum nr no poésie ph danske egnsgårde
fresca doro fior latte falengreen mediterranean rondele petit plasir roy jensens friland vevia bfree den sorte sød
"""

# Written apart or in another way, but one thing. Read on the words in order, both for
# the list and the label, before they are taken apart.
_PHRASES: tuple[tuple[str, str], ...] = (
    # Brands of more than one word, with words in them that would say something else.
    (r"nemt & grønt|nemt grønt|grøn balance|hvide sande|økolandet|den grønne slagter|den sorte gryde|tex ?mex|old el paso|blue dragon|first price|stay strong|god til madlavning|meget mere", " "),
    (r"(?:creme? ?fraiche?|fraiche)[ -]?dressing", "cremefraiche dressing"),
    (r"naturli\W+hak\w*", "plantefars"),
    (r"ritter sport", "chokolade"), (r"kims", "chips"),
    (r"naturli|alpro|oatly", "plantebaseret"),  # all they make is of plants
    (r"plante ?smør(?:bar)?", "plantebaseret smørbar"),
    (r"d[uü]r[uü]m ?(?:brød|ruller?|wraps?)|(?:tortilla )?wraps?", "tortilla"),
    (r"blomkåls? ?ris", "blomkålsris"),
    (r"flade? ?bønner", "fladbønne"), (r"sprøde? løg", "ristede løg"),
    (r"udblødte? (\w*bønner|kikærter|linser)", r"tørret \1"), (r"(bønner|kikærter|linser) udblødte?", r"tørret \1"),
    (r"mini ?agurk(?:er)?", "snack agurk"),
    (r"(?:spejl|pocherede?|blødkogte?|røre?) ?æg", "æg"), (r"engelsk sauce", "worcestershire sauce"),
    (r"light|lavt fedtindhold|lavfedt", "let"),
    (r"stang ?selleri", "blad selleri"),
    (r"(?:ris|risene) til (?:en )?(risotto|sushi|risengrød|grød)", r"\1 ris"),
    (r"(brød|boller|bollerne) til (?:en )?(burger|hotdog|pølse|sandwich|toast)\w*", r"\2 \1"),
    (r"ost til (?:en )?(pizza|gratin\w*)", r"\1 ost"),
    (r"(sauce|sovs|dej) til (?:en )?(pizza|pasta|tærte)\w*", r"\2 \1"),
    (r"skære ?ost", "skive ost"),
    (r"ud ?benede?|udbenet", "udenben"), (r"hånd ?pillede?", "pillet"),
    (r"til panering|let (?=sammenpisk|pisk)", " "), (r"snack ?peberfrugt\w*", "snackpeber"),
    (r"i egen (?:juice|saft|lage)", " "), (r"chopped", "hakket"),
    (r"pelati", "flåede tomater"), (r"pomodoro|pomodori", "tomat"), (r"fior di latte", "mozzarella"),
    (r"skole ?agurk(?:er)?", "snack agurk"),
    (r"kyllinge ?lår ?kød", "kyllingelår filet"),
    (r"gro[vf]\w* pita ?brød|pita ?brød,? gro[vf]\w*", "fuldkorn pita"),
    (r"taco ?sauce\W+medium", "taco sauce mild"),
    (r"salsa\W+medium", "salsa mild"),
    (r"creme? (?:fraiche?|fresh|fraice)\w*|cremefraiche?\w*|(?<!creme )\bfraiche?\b|sour cream|cremefraice", "cremefraiche"),
    (r"grana padano|grana", "grana"),
    (r"parmigiano(?: reggiano)?|parmesan ost|parmasan", "parmesan"),
    (r"frilands ?æg\w*", "friland æg"), (r"skrabe ?æg\w*", "skrabe æg"),
    (r"suppe ?høn\w*", "suppehøne"), (r"smør ?dej", "butterdej"),
    (r"k salat", " "), (r"hel(?:e kaffe)? ?bønner|kaffe ?bønner", "kaffe"), (r"(?:the|te) ?birkes", "tebirkes"),
    (r"tuborg squash", "sodavand"), (r"danablu", "blå skimmelost"),
    (r"gro[vf]\w* (?:wraps?|tortilla\w*)", "fuldkorn tortilla"),
    (r"(?:kæmpe|jumbo) ?rejer?|gambas|king ?prawns?", "vannamei reje"), (r"glas ?nudler", "glasnudel"),
    (r"bro[ck]+ol[iy](?:er|en)?", "broccoli"), (r"honning ?melon\w*", "honningmelon"), (r"(cantaloupe|galia) ?melon\w*", r"\1"),
    (r"philadelphia ?(?:ost)?|buko|cream cheese|fløde ost", "flødeost"),
    (r"salat ost", "salatost"),
    (r"smøre ost", "smøreost"),
    (r"hytte ost|cottage cheese", "hytteost"),
    (r"(?:aceto )?balsamico? ?(?:eddike|vinegar)?|balsamisk eddike", "balsamico"),
    (r"(?:soja|soya|soy)(?: ?(?:sauce|sovs))?(?! ?(?:bønne|mælk|drik|fløde|yoghurt|yogurt|olie|fri|is|creme|kødbolle|protein|fars|dressing)\w*)\b", "sojasauce"),
    (r"(?:soja|soya)(?= ?(?:bønne))", "soja"),
    (r"tamari", "sojasauce tamari"),
    (r"fish ?sauce|fiske? ?(?:sauce|sovs)|nam pla", "fiskesauce"),
    (r"(?:østers|oyster) ?(?:sauce|sovs)", "østerssauce"),
    (r"(?:sweet|sød|søde) ?chill?i(?: ?(?:sauce|sovs))?(?! mayo)", "sweetchili"),
    (r"tomat ?(?:pasta|pure|paste|koncentrat|purre)|koncentreret tomat(?:pure)?|pureed tomat", "tomatpure"),
    (r"(?:passata(?: di pomodoro)?|tomat ?passata|passere[td]e? tomat\w*|sigtede tomat\w*)", "passata"),
    (r"(?:karry|curry) ?(?:pasta|paste)", "karrypasta"),
    (r"miso ?(?:pasta|paste)", "miso"),
    (r"peanut ?butter|jordnødde? ?smør|peanutsmør", "peanutbutter"),
    (r"sesam ?pasta", "tahin"),
    (r"sød kartof\w*|søde kart\w*|sweet potato\w*|batat\w*", "sødkartoffel"),
    (r"(?:bage|store|stor) ?kart(?:of\w*)?", "bagekartoffel"),
    (r"asparges ?kart(?:of\w*)?", "aspargeskartoffel"),
    (r"skrælle ?kart(?:of\w*)?", "skrælle kartoffel"),
    (r"glas ?kartof\w*", "glas kartoffel"),
    (r"akacie ?honning|blomster ?honning", "honning"),
    (r"kartoffel ?mos|mos af kartof\w*", "kartoffelmos"),
    (r"fløde ?kartof\w*", "flødekartoffel"),
    (r"haricots? ?(?:verts?|vert)", "haricot"),
    (r"sugar ?snaps?", "sukkerært"),
    (r"sukker ?ært\w*", "sukkerært"),
    (r"cherry ?blomme ?tomat\w*", "cherrytomat blommetomat"),
    (r"cherry ?tomat\w*|cherrytomat\w*", "cherrytomat"),
    (r"(?:små|mini) tomat\w*|minitomat\w*", "cherrytomat"),
    (r"cocktail ?tomat\w*", "cherrytomat"),
    (r"fløde til madlavning", "madlavningsfløde"),
    (r"med skræl", " "),
    (r"blomme ?tomat\w*", "blommetomat"),
    (r"(?:rød|røde|gul|gule|grøn|grønne|orange) (?:snack ?)?peber(?=\s|$)", r"\g<0>frugt"),
    (r"pebere|peber ?frugt\w*|bell pepper", "peberfrugt"),
    (r"snack ?peber(?:frugt)?|mini ?peberfrugt\w*", "snackpeber"),
    (r"spids ?peber(?:frugt)?", "spidspeber"),
    (r"gule ?røddder|gulerods? ?", "gulerod "),
    (r"(?:snack|mini|baby|babymini) ?guler\w*", "minigulerod"),
    (r"persille ?rod\w*|persillerødder", "persillerod"),
    (r"knold ?selleri", "knold selleri"),
    (r"blad ?selleri|selleristængler|selleri stængler", "blad selleri"),
    (r"pak ?choi|pak ?choy|bok ?choy", "pakchoi"),
    (r"baby ?spina(?:t|ch)", "baby spinat"),
    (r"(?:baby|mini) ?kartof\w*", "små kartofler"),
    (r"løg røde?t?|røde?t? løg", "rødløg"),
    (r"løgringe?", "løgring"),
    (r"kartoffelbåde?|båd ?kartof\w*", "kartoffelbåd"),
    (r"oste?stænger|ostehaps", "ostehaps"),
    (r"(?:sovse?|sauce|mad) ?kulør", "kulør"),
    (r"hjerte ?salat\w*", "hjertesalat"),
    (r"feld ?salat", "feldsalat"),
    (r"(?:romaine|romana) ?(?:salat)?", "romaine"),
    (r"iceberg ?(?:salat)?", "iceberg"),
    (r"rucola ?salat|arugula", "rucola"),
    (r"grønt ?sags", "grøntsags"),
    (r"suppe ?urt\w*", "suppe urter"),
    (r"krydder ?urt\w*", "krydderurt"),
    (r"spring onions?|scallions?", "forårsløg"),
    (r"ristede? løg|løg ristede?", "ristetløg"),
    (r"hvidløgs? ?(?:pulver|granulat)|granuleret hvidløg|tørret hvidløg|stødt hvidløg", "hvidløgspulver"),
    (r"hvidløgsfed|fed hvidløg", "hvidløg"),
    (r"kidney ?bønne\w*|bønner? kidney|kidneybøne\w*|røde bønner|kidney beans", "kidneybønne"),
    (r"black beans", "sorte bønner"),
    (r"chick ?peas", "kikærter"),
    (r"(?:butter ?beans?|smørbønner)", "butterbønne"),
    (r"(?:edamame|soja) ?bønne\w*|edamame", "sojabønne"),
    (r"coconut milk|kokos ?mælk|kokosnødde? ?mælk", "kokosmælk"),
    (r"kokos ?fløde|coconut cream", "kokosfløde"),
    (r"(havre|mandel|soja|soya|ris|ærte|plante) ?(?:mælk|drik|mlk)", r"\1 drik"),
    (r"let ?mælk", "letmælk"),
    (r"skummet ?mælk", "skummetmælk"),
    (r"mini ?mælk", "minimælk"),
    (r"kærne ?mælk", "kærnemælk"),
    (r"piske? ?fløde|heavy cream|whipping cream", "piskefløde"),
    (r"mad(?:lavnings)? ?fløde", "madlavning fløde"),
    (r"pasta ?skruer?|skrue ?pasta|fusilli", "pasta skrue"),
    (r"pasta ?(?:sauce|sovs)", "pasta sauce"),
    (r"tomat ?(?:sauce|sovs)", "tomat sauce"),
    (r"(okse|svine|grise|gris|kyllinge|kalve|kalkun|lamme|hønse) ?fars", r"hakket \1"),
    (r"ground beef|minced beef", "hakket okse"),
    (r"kyllinge ?lår ?steaks?|kylling ?overlårs? ?steaks?", "kylling lårsteak"),
    (r"chicken thighs?", "kylling overlår"),
    (r"chicken breasts?", "kylling bryst"),
    (r"kyllinge? ?filet\w*|kylling filet\w*", "kylling bryst filet"),
    (r"(?:hakket )?(?:kalv og flæsk|kalv flæsk)", "hakket gris kalv"),
    (r"frilands ?gris", "gris"),
    (r"\bzittau\w*", " "),  # the ordinary yellow onion
    (r"(?:svine|grise) ?mørbrad\w*|mørbrad(?:\w*)? af gris|mørbrad gris|grisemørbrad\w*", "gris mørbrad"),
    (r"sprød ?stegte?", " "),
    (r"medister ?pølse\w*", "medister"),
    (r"rib ?eye(?: steak)?|entrecotes?|entrecôtes?", "entrecote"),
    (r"spare ?ribs?", "spareribs"),
    (r"gullasch|gulasch|goulash|okse ?tern", "okse tern"),
    (r"stege? ?flæsk", "flæsk"),
    (r"parma ?skinke", "parma"),
    (r"serrano ?skinke|spansk serrano", "serrano"),
    (r"land ?skinke", "landskinke"),
    (r"røget hamburgerryg", "hamburgerryg"),
    (r"varm røget", "varmrøget"),
    (r"kold ?røget", "røget"),
    (r"(?:hård|blød|let)kogte?", "kogt"),
    (r"(vanilje?|chokolade|jordbær|fløde)is", r"\1 is"),
    (r"cannellini ?(?:bønne\w*)?", "hvid bønne"),
    (r"skole ?mælk", "mælk"),
    (r"beauvais(?= (?:rødbed|rødkål|agurk|asie))", "syltet"),
    (r"cocktail ?pølse\w*", "cocktail pølse"),
    (r"frankfurter\w*", "frankfurter pølse"),
    (r"bratwurst\w*", "grill pølse"),
    (r"wiener ?pølse\w*|wienere?", "wiener pølse"),
    (r"blå ?musling\w*", "musling"),
    (r"(?:king|kæmpe|jumbo) ?rejer?", "stor reje"),
    (r"tun i vand", "tun vand"),
    (r"kat?te ?(?:mad|foder)", "kattemad"),
    (r"flor ?melis", "melis"),
    (r"rør ?sukker", "rør sukker"),
    (r"brown sugar|brun(?:t)? (?:farin|sukker)|mørk farin|puddersukker", "farin"),
    (r"lys farin", "lys farin"),
    (r"corn ?starch|majs ?stivelse|maizena", "majsstivelse"),
    (r"baking soda|tve ?kulsurt natron", "natron"),
    (r"baking powder", "bagepulver"),
    (r"tør ?gær", "tørgær"),
    (r"frisk gær", "gær"),
    (r"vanilje? ?(?:stang|stænger|korn|bean)\w*", "vaniljestang"),
    (r"vanille? ?sukker|vanilje ?sukker", "vanilje sukker"),
    (r"cacao", "kakao"),
    (r"koge ?chokolade|bage ?chokolade", "mørk chokolade"),
    (r"choco\b", "chokolade"),
    (r"toast ?brød", "toast"),
    (r"(?:burger|burgers?) ?(?:boller?|buns?|brød)", "burger bolle"),
    (r"(?:hot ?dog|pølse) ?brød", "hotdogbrød"),
    (r"hot ?dogs? ?pølse\w*", "hotdog pølse"),
    (r"pølse ?horns? ?pølse\w*", "pølsehorn pølse"),
    (r"pølse ?horn", "pølsehorn"),
    (r"(?:mini|små) ?(?:baguettes?|flutes?)|petits? pains?|miniflutes?", "mini baguette"),
    (r"pita ?brød\w*", "pita"),
    (r"naan ?brød\w*", "naan"),
    (r"(?:tortilla|tortillas) ?(?:brød|wraps?|pandekager)|madpandekage\w*", "tortilla"),
    (r"(?:taco|tacos) ?(?:skal\w*|shells?)", "tacoskal"),
    (r"taco ?(?:krydderi|spice ?mix|mix|seasoning)", "taco krydderi"),
    (r"tortilla ?chips|tortillachips|nacho ?chips|nachos", "tortilla chips"),
    (r"franske kartofler|kartoffel ?chips", "chips"),
    (r"pommes ?frites?|pomfritter|fritter|pommes", "pommesfrites"),
    (r"havre ?gryn|solgryn", "havregryn"),
    (r"cous ?cous", "couscous"),
    (r"perle ?couscous|israelsk couscous", "perlecouscous"),
    (r"perle ?byg", "perlebyg"),
    (r"(?:risotto|arborio) ?ris|arborio|risotto", "risotto"),
    (r"langkorn\w* ris|hvide? ris|løse ris", "ris"),
    (r"(?:brune|fuldkorns?) ?ris|ris fuldkorn|brune fuldkorns ?ris", "fuldkorn ris"),
    (r"ris ?nud\w*|rice noodles?", "risnudel"),
    (r"(?:æg|ægge) ?nud\w*|egg noodles?", "æg nudel"),
    (r"(?:cup|kop) ?nud\w*", "cupnudel"),
    (r"lasagne(?:tte)? ?(?:plader?|ark)", "lasagne"),
    (r"sol ?tørrede? tomat\w*", "soltørret tomat"),
    (r"mutti polpa|polpa", "hakket tomat"),
    (r"(?:knuste|hakkede|hakede|finthakkede) tomat\w*|tomat\w* (?:hakkede|hakket|knuste)", "hakket tomat"),
    (r"(?:blendede|purerede) tomat\w*", "passata"),
    (r"(?:flåede|hele flåede) tomat\w*|tomat\w* flåede|pelati", "flået tomat"),
    (r"flåede?(?= mand)|smuttede", "pillede"),
    (r"flåede?", "flået tomat"),
    (r"(?:lage?r?|klar) ?eddike", "klar eddike"),
    (r"(?:jomfru ?)?oliven ?olie|jomfruolie|eks\.? ?jomf\w* ?oliven ?olie", "olivenolie"),
    (r"(?:ekstra|eks|extra) (?:jomfru|jomf|virgin)|jomfru|jomf", " "),
    (r"raps ?olie", "rapsolie"),
    (r"solsikke ?olie", "solsikkeolie"),
    (r"sesam ?olie", "sesamolie"),
    (r"(?:mad|stege|smagsneutral|neutral) ?olie", "olie"),
    (r"æble ?cider ?eddike|æble ?eddike|cider ?eddike", "æblecider eddike"),
    (r"(?:ris ?vins?|ris|rice) ?(?:eddike|vinegar)", "ris eddike"),
    (r"mirin|ris ?vin(?!s)", "mirin"),
    (r"hvid ?vins? ?eddike", "hvidvin eddike"),
    (r"rød ?vins? ?eddike", "rødvin eddike"),
    (r"(?:hønse|kyllinge)(?:køds)? ?(?:bouil[li]on|fond)(?:s?terning\w*| terning\w*)?", "hønse bouillon"),
    (r"(?:okse)(?:køds)? ?(?:bouil[li]on|fond)(?:s?terning\w*| terning\w*)?", "okse bouillon"),
    (r"(?:grøntsags?|grønsags?|grøntsags) ?(?:bouil[li]on|fond)(?:s?terning\w*| terning\w*)?", "grøntsag bouillon"),
    (r"(?:bouil[li]on|suppe|fond)s?(?: ?terning\w*)|bouillon ?pulver|fond\b", "bouillon"),
    (r"(\w{3,}?)s?(?:fond)\b", r"\1 bouillon"),
    (r"(?:friskkværnet|kværnet|stødt)? ?(?:sort|sorte) ?peber(?! ?(?:korn|frugt))", "sort peber"),
    (r"peberkorn|hele? (?:sort|sorte) peber", "peberkorn"),
    (r"chili ?flager?|chili flakes?|crushed chili", "chili flage"),
    (r"tørret chili|stødt chili|chili ?pulver", "stødt chili"),
    (r"cayenne ?(?:peber)?", "cayennepeber"),
    (r"citron ?peber", "citronpeber"),
    (r"paprika ?pulver", "paprika"),
    (r"smoked paprika", "røget paprika"),
    (r"karry ?pulver|curry ?powder", "karry"),
    (r"garam ?masala", "garam masala"),
    (r"stød?te? (?=muskat|kardemomme|kanel|nellike|spidskommen|koriander|ingefær)", "stødt "),
    (r"kanel ?(?:stang|stænger)|hele? kanel|kanel hel\w*", "hel kanel"),
    (r"(?:flage|hav|himalaya) ?salt|salt ?flager|fleur de sel", "havet salt"),
    (r"groft ?salt", "grov salt"),
    (r"(?:fint|køkken|bord) ?salt|salt jod\w*|jod", "salt"),
    (r"citron ?(?:syre)", "citronsyre"),
    (r"(?:mørk|mørke) øl|pilsner|lager ?øl|hvidtøl", "øl"),
    (r"hvid ?vin(?!s)", "hvidvin"),
    (r"samsø ost", "samsøost"),
    (r"blå ?(?:skimmel)? ?ost|blå ?hvid ost|blåskimmel\w*", "skimmelost"),
    (r"hård ?ost", "hård ost"),
    (r"fast ost", "ost"),
    (r"skive ?ost|ost (?:i )?skiver", "ost skive"),
    (r"mellemlagret ost|madost", "ost"),
    (r"pizza ?ost|pizza ?topping", "pizzaost"),
    (r"gratinerings? ?ost|ost til gratinering", "revet ost"),
    (r"mini ?mozzarella|mozzarella ?(?:kugler|perler)", "mini mozzarella"),
    (r"syltetøj|marmelade|marm\b", "marmelade"),
    (r"plante ?(?:hak|fars)|veg\w+ (?:fars|hakket|hak)|hakket (?:vegansk|vegetarisk|plante\w*)", "plantefars"),
    (r"uden (?:tilsat )?sukker|u sukker|nul sukker|usødet|no sugar", "udensukker"),
    (r"tipo ?00", "tipo"),
    (r"uden skind|skindfri\w*", "udenskind"),
    (r"uden ben|benfri\w*", "udenben"),
    (r"uden (?:kerner|frø|sten|skal|stilk\w*|fedtkant|hinder|rodtrevler|top)", " "),
    (r"med (?:skind(?: og ben)?|ben|top|svær)", " "),
    (r"gluten ?(?:fri|free)\w*", "glutenfri"),
    (r"(?:laktose|lactose|lakto) ?(?:fri|free)\w*|lactofree", "laktosefri"),
    (r"ikke tilsat sukker|ikke tilsat", " "),
    (r"tilsat lage|max \d+|flere varianter|fra dagen før|en smule|ready to (?:serve|go|cook)", " "),
)  # fmt: skip

_ENDINGS = (
    "e",
    "r",
    "er",
    "n",
    "en",
    "et",
    "t",
    "ne",
    "erne",
    "ene",
    "rne",
    "s",
    "es",
    "ernes",
    "ens",
)
_JOINTS = ("", "e", "s", "er", "es", "n")
_SHORT = 3  # a short part is only read inside a longer word when it is listed below
# Parts of three letters or fewer that do come first or last in longer words.
_SHORT_PARTS = {"æg", "ost", "ris", "rug", "mel", "lam", "løg", "tun", "is", "kød", "kål", "vin", "mix", "lår", "te", "øl", "dej", "bær", "rør", "and", "hel"}  # fmt: skip
# ... but at the end of one only after something longer: "rand" is no duck, "mandelis" is ice.
_NOT_LAST = {"and", "is", "rug", "hel", "rør", "lam", "te", "øl"}


def _read(table: str) -> dict[str, str]:
    """Every way a part is written -> the part, from a table's lines."""
    forms: dict[str, str] = {}
    lines = [line.split() for line in fold(table).strip().splitlines() if line.strip()]
    for words in lines:
        for word in words:
            forms.setdefault(word, words[0])
    for words in lines:
        for word in words:
            if len(word) > _SHORT:
                for ending in _ENDINGS:
                    forms.setdefault(word + ending, words[0])
                if word.endswith("e"):
                    for ending in ("n", "r", "rne", "ns"):
                        forms.setdefault(word + ending, words[0])
                if word.endswith("el"):  # kartoffel, kartofler
                    forms.setdefault(word[:-2] + "ler", words[0])
                    forms.setdefault(word[:-2] + "lerne", words[0])
    return forms


THING_OF = _read(_THINGS)
FORM_OF = {form: part for form, part in _read(_FORMS).items() if form not in THING_OF}
THINGS = frozenset(THING_OF.values()) | {"pommesfrites", "pølsehorn", "vaniljestang", "landskinke", "citronsyre", "mirin", "løgring", "kartoffelbåd", "ostehaps", "pizzaost", "blomkålsris", "fladbønne", "suppehøne", "tebirkes", "glasnudel", "grana", "honningmelon", "cantaloupe", "galia"}  # fmt: skip
FORMS = frozenset(FORM_OF.values()) | {"flået", "tamari"}
PLAIN = frozenset(fold(_PLAIN).split())
HOME = frozenset(fold(_HOME).split())
BRANDS = frozenset(fold(_BRANDS).split())
_KNOWN = {**FORM_OF, **THING_OF, **{word: word for word in (*THINGS, *FORMS)}}
_LONG = {word for word in _KNOWN if len(word) > _SHORT} | _SHORT_PARTS
_COMPILED = tuple(
    (re.compile(rf"(?<![a-zæøå])(?:{fold_pattern(p)})(?![a-zæøå])"), to) for p, to in _PHRASES
)
_ANY_PHRASE = re.compile(
    rf"(?<![a-zæøå])(?:{'|'.join(fold_pattern(p) for p, _ in _PHRASES)})(?![a-zæøå])"
)
_ABBREVIATIONS = {
    "hk": "hakket", "fuldk": "fuldkorn", "eks": "ekstra", "dress": "dressing", "bredbl": "bredbladet", "kart": "kartofler",
    "sennpsmarin": "marineret", "choko": "chokolade", "peanu": "peanut", "honningrist": "honning ristet", "formodn": "moden",
    "grønts": "grøntsag", "bbq": "barbecue", "ds": "dåse", "past": "pasteuriseret",
}  # fmt: skip


def words_of(text: str) -> list[str]:
    """The lower-case words of a text, accents and the shops' shortenings read."""
    low = re.sub(r"\bu/", "uden ", fold(text))
    out: list[str] = []
    for word in re.findall(r"[a-zæøå]+", low):
        out.extend(_ABBREVIATIONS.get(word, word).split())
    return out


@lru_cache(maxsize=16384)
def split(word: str) -> tuple[str, ...]:
    """The parts a word is written together of, or the word itself when a piece of it is
    unknown ("kyllingebrystfilet": kylling, bryst, filet; "ostindisk": itself)."""
    if word in _KNOWN:
        return (_KNOWN[word],)
    best: dict[int, tuple[str, ...]] = {0: ()}
    for end in range(2, len(word) + 1):
        options = []
        for start in range(end - 1):
            before = best.get(start)
            piece = word[start:end]
            if before is None or piece not in _LONG:
                continue
            if end == len(word) and piece in _NOT_LAST and start < 4:
                continue
            options.append((*before, _KNOWN[piece]))
        for joint in _JOINTS[1:]:  # kylling-e-bryst, hvidløg-s-brød
            at = end - len(joint)
            if end < len(word) and at > 1 and word[at:end] == joint and best.get(at):
                options.append(best[at])
        if options:
            best[end] = min(options, key=len)
    if len(word) in best:
        return best[len(word)]
    if known := _fuzzy(word):
        return (known,)
    # Something new of a thing we know: "cæsardressing", "solskinsboller".
    for start in range(3, len(word) - 3):
        if THING_OF.get(word[start:]) and len(word[start:]) > _SHORT:
            return (_stem(word[:start]), THING_OF[word[start:]])
    return (_stem(word),)


def food_word(word: str) -> bool:
    """Is a (small-letter) word something to eat that the lists know, whole or in parts?"""
    found = split(word)
    return word in _KNOWN or len(found) > 1 or found[0] in THINGS


def _stem(word: str) -> str:
    """An unknown word without its ending, so "kornblomster" is "kornblomst"."""
    if len(word) > 5 and word.endswith("s"):
        word = word[:-1]
    for ending in ("erne", "ene", "er", "en", "et", "e", "r"):
        if word.endswith(ending) and len(word) - len(ending) >= 4:
            return word[: -len(ending)]
    return word


_BY_LENGTH: dict[int, list[str]] = {}
for _word in {
    w for line in _THINGS.split("\n") for w in (*line.split(), f"{line.split(' ')[0]}er")
}:
    if len(_word) >= 6 and _word in THING_OF:
        _BY_LENGTH.setdefault(len(_word), []).append(_word)


def _fuzzy(word: str) -> str | None:
    """The one thing a misspelt word is ("champinjon"), a letter wrong, missing or too
    many; None when it could be more than one, or is too short to say."""
    if len(word) < 7:
        return None
    found = {
        THING_OF[known]
        for size in (len(word) - 1, len(word), len(word) + 1)
        for known in _BY_LENGTH.get(size, ())
        if known[:2] == word[:2] and _one_letter(word, known)
    }
    return found.pop() if len(found) == 1 else None


def _one_letter(a: str, b: str) -> bool:
    """Are two words the same but for one letter (or two that changed places)?"""
    if len(a) > len(b):
        a, b = b, a
    at = next((i for i, (x, y) in enumerate(zip(a, b, strict=False)) if x != y), len(a))
    if len(a) == len(b):
        return a[at + 1 :] == b[at + 1 :] or (a[at : at + 2] == b[at : at + 2][::-1] and a[at + 2 :] == b[at + 2 :])  # fmt: skip
    return a[at:] == b[at + 1 :]


@lru_cache(maxsize=16384)
def parts(text: str) -> tuple[str, ...]:
    """The parts of a text in order, plain words and brands too (gate.py weighs them)."""
    low = " ".join(words_of(text))
    if _ANY_PHRASE.search(low):  # most texts have none of them
        for pattern, to in _COMPILED:
            low = pattern.sub(to, low)
    out: list[str] = []
    for word in low.split():
        if word in PLAIN and word not in _KNOWN:
            out.append(word)
        elif word in _KNOWN:
            out.append(_KNOWN[word])
        elif word in BRANDS or word in HOME:
            out.append(word)
        else:
            out.extend(split(word))
    return tuple(out)


def is_known(part: str) -> bool:
    """Is a part one the table has (food or its form), not a name or a misread word?"""
    return part in THINGS or part in FORMS
