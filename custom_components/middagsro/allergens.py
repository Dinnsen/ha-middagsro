"""What food has in it, told by its name or by the shop's own ingredient text.

Three answers for a thing and a rule (:func:`judge`), never more than is known:

``has``  it is the thing, or it is (nearly) always made with it: a pizza has wheat and
         milk, a bouillon celery, fiskepinde wheat. Not bought without the family's yes.
``may``  it often has it, and the name doesn't say: sausages and milk, curry and mustard.
         Bought, and the family is told to read the package.
``""``   nothing known. That is no promise: the app says so, and so must the texts.

Where the shop gives a product's own ingredient text (REMA does), that is read instead
(:func:`judge_declaration`): then "nothing" is the shop's word for it, not only a name's.

A rule is four lists of words in :data:`FOODS`. ``is`` is the food itself, the only list
an ingredient text is read by; ``has`` and ``may`` are dishes and products; ``no`` is what
only looks like it ("kokosmælk", "granatæble", "ungkvæg"). ``*`` stands for the rest of a
word (``hvede*``, ``*brød``, ``*mælk*``), ``_`` for a space. A wrong answer is put right by
a word here, and by nothing else. Everything is pure: no Home Assistant, no network.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache, lru_cache
import html
import re
from typing import TYPE_CHECKING, NamedTuple

from .letters import UNSEEN, fold, fold_pattern
from .lexicon import food_word

if TYPE_CHECKING:
    from collections.abc import Iterable

HAS, MAY, NOTHING = "has", "may", ""

# ------------------------------------------------------------------ the words

_PLANTS = r"(?:kokos|havre|mandel|soja|soya|ris|ærte|cashew|plante|hampe|hørfrø|quinoa|majs)"
_VEGAN = r"(?:vegansk?e?t?|plantebaser[a-zæøå]*|plante)_?"
_GREEN = rf"(?:{_VEGAN}|vegetar[a-zæøå]*_?|veggie_?|kødfrie?_|soja_?|tofu|falafel|linse|bønne|kikærte|svampe|grøntsags|grønsags|grønt|selleri|kartoffel|blomkåls|gulerods|rødbede|squash|aubergine|portobello|quorn_?|bulgur)"
_POULTRY = r"(?:kyllinge_?|kylling|kalkun_?|ande_?|høns?e_?|lamme_?|vildt|kanin)"
_SEA = (
    r"(?:fiske?_?|lakse?_?|torske?_?|tun|sej|silde?|makrel|krabbe|reje|hummer|muslinge|rødspætte)"
)
_MINCED = r"(?:fars|frikadeller?|deller?|bøf|bøffer|steaks?|pølser?|nuggets|schnitz\w+|kød|kødboller?|boller|postej|paté|pate|bacon|skinke|filet|filetter|burger\w*|medister|kebab|spegepølser?|pålæg|salami|chorizo|pepperoni|tatar|carpaccio|strimler|stykker|lasagner?|lasagneplader|bolognese|kødsovs|gullasch|stroganoff|karbonader?|farsbrød|culotter?|koteletter?|mørbrad\w*|nakke\w*|spareribs?|lever|steg|bolognese|hotdogs?|rullepølser?|pastrami)"

# A word that only sounds like something to be read on ("SNACK AGURKER", "SMØRBAR").
_COMMON = """
smørbar* *smørbar *olie piskbar madbar holdbar* spisbar* brugbar* *bær*mix bærmix* svampemix* salatmix* *salatblanding* *kålsblanding* *kålblanding* broccoliblanding*
grøntsagsblanding* grøntblanding* suppeblanding wokblanding* wok_blanding* risblanding* frugtblanding* urteblanding* salatblanding* chili_mix* salat_mix* mix_salat* crisp_mix* mix_crisp*
snack_agurk* snackagurk* snack_peber* snackpeber* snack_guler* snackguler* snack_tomat* snacktomat* bananchips* banan_chips* æblechips* kokoschips*
creme_fraich* creme_dress* sushi_ris* sushiris* poke_og_sushi* risotto_ris* risottoris* bulgur_risotto citronsmag* *citronsmag* *røgsmag* frugtsmag* *limesmag* *bærsmag* vaniljesmag*
burger_slic* pølsebrød* pølse_brød* pølsehornsd* pølsehorn_dej tærtedej* pizzadej* mesterpålæg* suppehøn* suppekød* sovsekulør* madkulør* kageform* muffinform* *kødsnor* sandwich_spread_ sandwichsk* fondant* eddikesalt*
"""  # fmt: skip

# rule: (the food itself, what nearly always has it, what often has it, what only looks so)
_TABLE: dict[str, tuple[str, str, str, str]] = {
    "gluten": (
        """
        gluten *gluten hvede* *hvede mel *mel melmix melblanding* *melblanding meljævning* fuldkornsmel rug rug* byg byg* spelt*
        ølandshvede* durum* semulje* semolina* emmer enkorn kamut* triticale malt malt* *malt *malteddike havre havre*
        bulgur* *bulgur couscous* *couscous cous_cous perlespelt perlebyg perlegryn seitan* grahams* graham fuldkornsgryn
        wheat barley rye
        """,
        """
        pasta pasta* *pasta spaghet* *spaghetti penne* fusilli* fettuc* tagliatel* tagliolini linguin* rigatoni* *makaroni makaron*
        maccheron* macaron* lasagn* *lasagne *lasagner cannellon* conchigl* farfall* orzo orecchiette pappardelle* bucatini
        capellini vermicelli ditalini cavatapp* casarecce* trofie* mafald* paccheri* gemelli tortiglioni mezze* suppehorn*
        suppenud* ravioli* *ravioli tortellin* tortellon* *tortellini agnolotti cappelletti girasoli mac_and_cheese mac_n_cheese
        gnocchi* spätzle* nudel* nudl* *nudler *nudel *noodle* noodle* udon* ramen* soba somen
        brød* *brød *brødet *brøds* brøds* bolle boller *boller *bolle *bollen bollemix bolledej baguet* *baguette *baguetter flute flutes flüte* *flutes
        ciabat* focac* foccac* naan* pita* chapat* lavash* tortilla* *tortilla *tortillas wrap* *wrap *wraps burrito* quesadil* enchil*
        brioche* *brioche bun buns *bun *buns *buns* sandwich* *sandwich *sandwiches toast* *toast *toasts bagel* *bagel croissan* *croissant*
        giffel* gifl* giffl* pølsehorn* smørhorn* ostehorn* horn wienerbrød* kringl* *kringle rundstyk* *rundstykker birkes_stykke* birkesstykke* birkesbrød* frøstykke* kernestykke* peber_stykke tebirkes
        grissini* kiks* *kiks crackers cracker *crackers knæk knækbrød* skorper tvebak* kage kager *kage *kager *kagen kagebund* kagemix* cake* *cake *cakes
        brownie* *brownie* cookie* *cookies muffin* *muffin* cupcake* vaffel* vafler *vaffel *vafler isvafl* småkag* lagkage* *bund *bunde
        tærte* *tærte *tærter quiche* pie *pie dej *dej dejplade* filo fillo filodej* phyllo butterdej* *dejen dej*
        pizza* *pizza *pizzaer calzone* tartelet* *fras cornflakes corn_flakes weetabix* solgryn mysli* muslien musli musliba* muesli* *müsli *mysli granola* *granola
        ymerdrys rasp *rasp panko* paner* *paneret *panerede schnitzel* *schnitzel nuggets *nuggets nugget *nugget fiskepin* cordon_bleu cordonbleu croutoner* crouton* *croutoner
        bechamel* mornay* *mornay* opbagt* sauce_brun brun_sauce brun_sovs brune_sauce* brunsauce brunsovs i_sovs *skysauce champignon_sauce champignonsauce champignonsovs
        sojasauce* sojasovs* soyasauce* soyasovs* soy_sauce soja_dressing sojadressing sød_soja mørk_soja lys_soja kikkoman teriyaki* *teriyaki* hoisin* *hoisin*
        øl hvidtøl* juleøl* påskeøl* maltøl* specialøl* fadøl* hvedeøl* dåseøl* skibsøl* pilsner* pilsener* *pilsner lagerøl porter stout pale_ale brown_ale ipa weissbier hvedeøl guinness carlsberg heineken weissbier flerkorn* *flerkorn*
        ristede_løg *ristede_løg ristet_løg ristedeløg løgringe* løg_ringe* forårsrul* springrolls spring_roll* vårrul* *ruller_vegetar dumpling* gyoza* *gyoza wonton* dim_sum siu_mai bao* samos* pirog* empanad* tempura* *tempura indbagt* *wellington butterdejs*
        kammerjunker* æblesk* klejne* *donut* donut* doughnut* berliner berlinere *berliner spandauer* surimi* crabsticks crab_sticks kroket* *kroketter kødboll* boller_i_karry kødbolle*
        mælkesnit* chili_cheese* cheese_tops torpedorej* torpedo_rej* torpedo* fish_and_chips fish_chips hotdogs hot_dogs hotdog hot_dog hotdogbrød* burgerbol* burgere cheeseburger* hamburger hamburgere pandekag* *pandekager *pandekage crepes crepe
        wasa finn_crisp bavinchi kohberg schulstad karrysauce flødesovs hvid_sauce pebersauce* tiramisu* cheesecake* strudel* *strudel baklava* roulade* churros* krydderbol* fish_fingers fiskefrikadel* popsies havrefras
        mazarin* kransekagebund wafers ladyfinger* savoiardi* lasagneret moussaka* lakridspiber* twix kitkat kit_kat digestive* oreo* marie*kiks tortelloni leverpostej* frugtgrød_med farsbrød* hakkebøf_i_sovs
        håndværker* gravy* fiskegratin* *vaniljekranse* småkager kanelsnegl* pizzasnegl* ostesnegl* wienersnegl* chokoladesnegl* bagersnegl* cruesli* guldkorn lakridskonfekt* romkugl* trøstammer træstam* brunsviger* välling* vælling* tuborg*
        fiskefing* pebernød* oatly* soja soya
        special_k cheerios* pumpernickel* pain_au_* pain_aux_* smørdej* *smørdej worcestershire* worchester* bueno* kinder_bueno* smørkiks* smørkag*
        krisprolls* frosties* rice_krispies* oetker_ristorante* ristorante_pizza* spagetti* *spagetti spageti* *spageti
        indomie* mi_goreng* mie_goreng* ferrero_rocher* rocher bryghus* lager royal_classic* royal_export* royal_pils* springrul* spring_rul* *springruller scone* *scones pretzel* *pretzels saltstæng* saltstang* blini* ebly freekeh farro knødel* *knødel lefse* hvedetortilla* fladbrød* *fladbrød
        """,
        """
        pølse* *pølse *pølser medister* *postej* pate *pate *pate* paté* *paté farsere* *fars frikadel* *frikadeller *frikadelle *deller ~fiskebol* ~fiskekag* fiskefars kebab* *kebab karbonade* krebinet* *bøf *bøffer
        *suppe *supper suppe supper *sauce *saucer sauce sovs *sovs bouillon* *bouillon *fond fond *jævner jævner bouillonterning* suppeterning* *gryderet gryderet* *gryde *gryderetter færdigret* *gratin gratin* *mos_pulver *kartoffelmos kartoffelmos
        marinade* *marinade marinere* *marineret *marinerede bbq* *bbq barbecue* yakitori* østerssauce* østerssovs* worcest* wokret* wok *wok woksauce* *chips *snacks snack snacks nachos
        chokolade* *chokolade choko* lakrids* *lakrids iskage* konfekt* *konfekt *bar bar bars *barer proteinbar* müslibar* *pulver_protein proteinpulver
        falafel* *falafel hummusret* vegetar* vegansk* vegan plantefars* plantehak* *plantehak veggie* plantebøf* oumph* quorn* krydderiblanding* kryddermix* *mix mix *blanding røsti* rösti* mos budding* kagecreme* tacokit taco_kit fajita* taco_mix *burger burger
        cider alkoholfri_øl *æbleskiver sushi* *salat_pasta måltidssalat* *dressing dressing* remoulade* havredrik_glutenfri leverpostej* *lasagnette risifrutti* *drik_korn wasabi* *smag fyld* fromage* marcipan*
        ~grød ~grøden
        """,
        """
        glutenfri* *glutenfri* ris rismel *rismel majsmel *majsmel majsstivelse kartoffelmel *kartoffelmel kokosmel mandelmel* boghvede boghvedemel* boghvedegryn* boghvedekern* boghvedegrød* boghvedespag* boghvedefl* kikærtemel tapiokamel tapioka*
        hirsemel sojamel lupinmel teffmel hørfrømel sesammel nøddemel quinoamel ærtemel linsemel benmel fiskemel hasselnøddemel kastanjemel johannesbrødkernemel johannesbrød* guarkernemel johannesbrødmel kødmel
        *karamel karamel* kamel tummel gummel *skimmel himmel *himmel rummel rug_by bygning* bygge* byg_selv bygselv* rugby* ruge* maltodextrin* maltodekstrin* malta maltitol* maltose maltesisk*
        risnudl* ris_nud* ris_noodl* glasnud* glas_nud* risspag* rispast* majspast* ris_past* majs_past* majs_spag* majs_penne majs_fusil* kikærtepast* linsepast* ærtepast* bønnepast* bønnespag* edamamepast* sojabønnepast* sojabønnespag* konjac* shirataki* sød_kartoffel* quinoapast* *majskiks majskiks* riskiks* *riskiks riskage* *riskager majskager ris_kager ris_kiks majs_kiks linsekiks kikærtekiks risvermicelli ris_vermicelli boghvede_nudler boghvedenudler zoodles squashspag* squash_spag* græskarspag*
        tomatpast* karrypast* currypast* chilipast* misopast* peberpast* sesampast* nøddepast* mandelpast* peanutpast* jordnøddepast* hvidløgspast* olivenpast* ansjospast* krydderpast* krydderipast* harissapast* wasabipast* tamarindpast* vaniljepast* dadelpast* kakaopast* *karrypasta *currypasta *krydderipasta sojabønnepasta rejepast* paprikapast* kikærtepasta ingefærpast* citrongræspast* tandooripast* løgpast* urtepast* ædikepast* *tacopasta
        curry_past* karry_past* tomat_past* chili_past* miso_past* sesam_past* tandoori_past* tikka_past* masala_past* tikka_masala_past* green_curry_past* peber_past* krydder*_past* hvidløgs_past* vanilje_past* rød_karry_past* grøn_karry_past*
        pastasauc* pastasovs* pastakryd* pastaske* pastaost* pasta_sauc* pasta_sovs* pastaret_glutenfri pastavand* pastagryd*_uden pizzasauc* pizzasovs* pizza_sauc* pizzakryd* pizzatopp* pizza_topp* pizzaost* pizza_ost pizzafyld* pizzaskink* pizzasalat* pizzasten
        tortilla_chips tortillachips tortilla_chip tortillachip* majs_tortilla_chips tortilla_espan* spansk_tortilla spanish_tortilla tacochips taco_chips tacoskal* taco_skal* taco_shell* tacoshell* tortillakryd* *nachos burritokryd* burrito_kryd* fajitakryd* enchiladasauc* enchilada_sauc* burrito_mix
        sandwich_spread sandwichspread sandwichsk* sandwich_sk* sandwichpålæg sandwichagurk* sandwich_agurk* sandwichost sandwichcheddar toastost* toast_ost toastskiv* toast_skiv* toastskink* toast_skink* hotdog_ketchup hotdogketchup hotdog_pølse* hotdogpølse* hot_dog_pølse* hotdog_dressing hotdog_agurk* hotdogagurk* hotdogsennep pølsebrødsl* brødkryd* brødbakke bollekryd* kagekryd* brunkagekryd* kageglas* kagepynt* kagefyld* kagekrymmel* kageform* muffinform* tandpasta* bageform* wrapsauce
        kransekage* marcipandej marengsbund* risboller ris_boller energibol* energi_bol* dadelkug* melbol*_risn køl køl_øl kølig *køl brøndkars* brøndkarse *kartoffelboller kærnemælkshorn næsehorn enhjørning* majsrasp raspber* raspede rasp_af_ris* rasp_af_majs* ris_rasp majs_rasp smørrebrødsst* knækæbl* knækkål knækærter knæksalat knækspinat knækpølse* *ærteknæk brødkrumme_glutenfri peanutkiks_ris
        risflager majsflager rismælk baobab baobab* tamari* tamari glutenfrit crunchy_dream sodavandsis øllebrødskryd* ginger_ale ingefærøl ginger_beer rodøl blomkålsbund* blomkålspizza* blomkålsnud* majsboller flødeboller_glutenfri ostekugler makroner makron* frugtkage_pynt kassava* piskefløde kalendermalt byg_burger rispapir* ris_papir malted_vinegar_free majs_wrap mandelbund* mandelbrød_glutenfri nøddebund* jordnøddekugler marie marietomat* kokosboller kokosbolle chiafrø hampemel bananmel proteinmel_ærte ærteprotein kokoskager
        tuborg_squash* hotdog_sennep* hotdogsennep* wasabi_past* wasabi_pasta grødris* grød_ris*
        alpro_soya* alpro_soja* soya_drik* soja_drik* soja_yog* soya_yog* tomatsauc* chilisauc* kirsebærsauc* fiskesauc* fish_sauc* chili_sauc* sweet_chili* sød_chili*
        marcipanbrød* marcipan_brød*
        gammel* caramel* formel harissa_pasta harissa_past* chili_pasta tahin_pasta
        """,
    ),
    "milk": (
        """
        mælk* *mælk *mælk* milk *milk fløde* *fløde *fløde* smør *smør smørbar *smørbar smørbart ghee ost *ost oste* *oste *osten danablu* friskost* yoghurt* *yoghurt* yogurt* *yogurt* jogurt* yoggi skyr* *skyr
        creme_fraiche* cremefraiche* *cremefraiche creme_fraich* fraiche* *fraiche kvark* *kvark kvarg* quark crème_fraiche parmesan* *parmesan parmigian* grana* padano* *mozzarella* mozarella* mozzerella* feta feta* *feta ymer tykmælk* a38 a_38
        ricotta* mascarpon* brie *brie camembert* *cheddar* cheddar* halloumi* hallumi* haloumi* grillost* gouda* havarti* danbo* *emmental* emmentaler* gruyere* gorgonzola* roquefort* burrata* stracciatella stracchino pecorino* manchego* provolone* edamer* maribo esrom* taleggio* scamorza* fontina*
        comte raclette* appenzell* vesterhavs* gammelknas *blåskimmel* blå_skimmel* hvidskimmel* salatost* gedeost* chevre* paneer* labneh* koldskål* valle valleprot* valleprotein* valle* whey* kasein* *kaseinat* casein* laktose* laktalbumin* lactose* kærnemælk* cheese* *cheese cream creamy butter dulce_de_leche
        philadelphia* buko* boursin* rondele* apetina* castello* arla cheasy* mælkebar port_salut kærgården* lurpak* bakkedal* smøreost* cream_cheese karolines cottage_cheese kefir* filmjölk* bufala bøffelmozzarella* babybel* babybell* cheese_dip puck mejeri* osteha* skæreost* skiveost* laktosefri* lactofree *flødeis flødekaram*
        cremefrais* creme_frais* smørblend* smør_blend*
        fraice* cremefraic* creme_fraic*
        santa_lucia* smetana* *smetana cocio* cultura gaio* mysost* myseost* brunost* gjetost* kondensmælk* skummetmælk* *mælkepulver valle*
        """,
        """
        pesto* *pesto pizza* *pizza *pizzaer lasagne *lasagne lasagner lasagnett* mornay* *mornay* bechamel* cremefine* kagecreme* vaniljecreme* custard* creme_brulee* is flødeis *flødeis vaniljeis chokoladeis jordbæris hindbæris vaffelis nøddeis mandelis lakridsis nougatis pistacieis karamelis yoghurtis skyris dessertis økois softice* ritter_sport* sc_onion* sc_o  soft_ice gelato* sundae* isvafl* ispind* iskage* milkshake* *milkshake pannacotta panna_cotta* tiramisu* risalamand* ris_a_la_* risengrød* mælkesnit* cheesecake* *cheesecake
        chokolade *chokolade hvid_choko* milk_choko* choko nutella nøddecreme* mælkechoko* kinder* toblerone* daim* marabou snickers* mars_bar twix* bounty* gajol_flød* karrysauc* flødekartof* flødegrat* gratin* *gratin *gratineret* gratinere* carbonara* *carbonara cæsar* caesar* cesar* ceasar* tzatziki* tzaziki* taztziki* ranch* raita* tikka_masala* butter_chicken* korma* alfredo* *alfredo bolognese_pizza
        ravioli* tortellin* tortellon* girasoli* quiche* tærte *tærte_med cordon_bleu cordonbleu chili_cheese* quesadil* fondue* ostefondue* stroganoff* moussaka* sc_onion sc_&_onion sc_o sc sour_cream* sourcream* remoulade_flød pizzatopp* pizza_topp* revet_texmex revet_pizza* hytteost* cappuccin* *cappuccino* caffe_latte* *latte latte* latte_mac* iskaffe* kakaodrik* kakaoskummet* proteinpudding* protein_pudding* *pudding chokoladebudding* mælkeskum* cremet_skyr boller_i_karry cheez* halloumib* hvid_sauce* hvid_sovs* mac_and_cheese mac_n_cheese
        magnum* toms_guld* nusica* chokoladecreme* æbleskiv* pandekag* *pandekager *pandekage belgisk*_vaf* drømmekag* *fromage fromage* *mousse mousse* välling* vælling* re:(?:lakse?|spinat|porre|løg|skinke|kyllinge?|oste?|grøntsags|broccoli|asparges|tomat|svampe|kartoffel|fiske?|tun)tærte[a-zæøå]*
        peberrodscreme*
        smørdej* *smørdej ben_jerry* ben_and_jerry* kanelsnegl* smørkiks* smørkag* bueno* kinder_bueno*
        jerry_s* jerrys*
        brioche* *brioche
        kelsen*
        mazarin* brunsviger* smørkage* tarteletfyld* nocciolata* ferrero_rocher* rocher reese* *bisque bisque* hummerbisque*
        """,
        """
        margarine* *margarine becel* minarine pølse* *pølse *pølser *postej* leverpostej* pate* *pate paté* *paté* frikadel* *frikadeller *frikadelle kødbol* boller *boller bolle *bolle medister* nugget* *nuggets fiskepin* paner* *paneret *panerede brioche* croissan* *croissant* naan* ~butterdej* wienerbrød* kringl* *snegle *snegl spandauer*
        kage* *kage *kager brownie* *brownie* cookie* *cookies muffin* *muffins donut* *donuts vaffel* vafler *vafler pandekag* *pandekager småkag* kiks* *kiks suppe* *suppe *supper sauce* *sauce *saucer sovs* *sovs dressing* *dressing dip* *dip dips færdigret* *gryderet* gryderet* *mos *kartoffelmos røsti* rösti* risotto* *risotto polenta* bearnais* *bearnaise* hollandais* *hollandaise* coleslaw* kartoffelsalat*
        *chips chips snacks *snacks *krydderi krydderi* ~mørk_chok* ~mørke_chok* ~mørkchok* ~mørkt_chok* ~chokolade_mørk ~*_chokolade_70 ~butter_dej choko* chokolade* *chokolade* muslien mysli* granola* fyldt_pasta* *bar bars *bars barer *barer protein* lakrids* karamel* *karameller nougat* marcipan_choko* konfekt* flødebol* fromage* *fromage fløde_alternativ* *alternativ* *alternativ budding* sorbet* raket* cider_cream *salat_mayo skinkesal* *salami salami* spegepøl* måltidssalat* sandwich* *sandwich wrap *wrap burger* *burger kebab* *kebab smørrebrød* tærte* *tærte *tærter strudel* kroket* *kroketter falafel* *falafel gnocchi* fyld* *fyld guacamole* mælkefri_smag indbagt* kakao* *kakao* gyoza* fiskefrikad* *creme* creme* cremet* cremede* kærnemælkspulver tortilla_chips_med *smag chorizo* vegetar* surimi* likør* *likør baileys* fudge* *fudge ymerd_
        """,
        rf"""
        re:{_PLANTS}(?:nødde?)?_?(?:mælk\w*|fløde\w*|yoghurt\w*|yogurt\w*|smør|ost|ostes|skyr|fraiche|creme\w*|drik\w*|milk|cream|gurt\w*)
        re:(?:kokos|havre|soja|soya|vegansk?e?t?|plante[a-zæøå]*|oat)_?is
        re:{_VEGAN}[a-zæøå]*
        kokosis havreis sojais veganske* jordnøddesmør* jordnødde_smør jordnøddemælk peanutsmør peanut_butter* peanutbutter* mandelsmør nøddesmør* nødde_smør cashewsmør kakaosmør* kakao_smør *kakaosmør sheasmør shea* æblesmør græskarsmør tahinsmør mandel_smør cocoa_butter nut_butter almond_butter
        mælkefri* *mælkefri* mejerifri* dairy_free dairyfree mælkesyre* mælkebøtte* mælkesyr* mælketand *mælkesyrekultur coconut_milk coconut_cream *coconut* almond_milk oat_milk soy_milk ice_cream_cone creamfields smøre smøres smørelse smørrebrød* smørepålæg smørekrans smørre* smøremiddel smørkugle_ sennep_smør
        kost råkost *frokost vegankost husmandskost børnekost toast *toast most *most post *post rost frost *frost kompost provost skost prost fasttømret råkost* tilkost forkost frokost* *frokost morgenkost *lavkost gnister ostepop ostehøvl* ost_høvl osteklokk* ostesk* ostebræt ostelærred ost_ers østers* osterand* osteo* ostindisk* ostefri
        is_terninger isterning* knust_is is_vand isvand* iste is_te *iste iskaffe_sort isbjerg* issalat* is_salat iceberg* ises sodavandsis* sodavands_is raket_is vandis* vand_is saftis* saft_is frugtis* sorbetis* is_bægre isbægre* is_vafler iskage_vegan slush_is is_pose* isglasur is_til_pynt ispinde_af_saft
        grisk* granat* grana_til granatæb* pizzasauc* pizza_sauc* pizzasovs* pizzakryd* pizza_kryd* pizzadej* pizza_dej* *pizzadej pizzabund* pizza_bund* *pizzabund pizzamel* pizza_mel pizzasten pizzaskink* pizzafyld pizzasalat* pizzask* pizzablend lasagneplad* lasagne_plad* *lasagneplader lasagneblad* lasagne_blad* lasagnekryd* lasagne_kryd* lasagneblanding lasagnetteblanding
        butternut* butter_nut* butter_beans butterbeans butterbean* butterbønn* butter_bean butterfly* butterscotch_ cream_crackers creamcrackers grana_æble avocado_smør rhode* radis* tagine kvarkfri cremor* shaving_cream valle_de vallens* vallø* vallensbæk valles vallo* esromgård arlanda puckle mariboe ymerdrys arla_plant castelloni havregrød rismælk* mandeldrik havre_drik naturli* oatly* alpro* violife* plantekøkken* oumph* plante* simply_v vemondo* gouda_hollandsk_tul chokoladefri chokoladebrun chokolade_mynte_plante mynte_chokolade_plante kakaonibs kakaopulver* kakao_pulver kakaobøn* *madlavningskakao kakao_til chokoladeknap_mørk
        vegansk_* laurbær* peanut_butter_cream* peanut_butter_crunch* peanutbutter_cream*
        re:(?:soj|soy)a_?(?:sauc|sov|dres)[a-zæøå]* tomatsauc* tomatsovs* chilisauc* chili_sauc* chilisovs* fiskesauc* fish_sauc* soy_sauc* oyster_sauc* østerssauc* østers_sauc* østerssovs* hoisinsauc* hoisin_sauc* teriyakisauc* teriyaki_sauc* barbecuesauc* bbq_sauc* kirsebærsauc* kirsebærsovs* worcest* hot_sauc* æblesauc* sweet_chili* sød_chili* cocosm* cocosf* cocosy* æblemos* sesam_dres* goma_dres* soltørred*
        """,
    ),
    "egg": (
        """
        æg *æg ægge* *ægge* egg eggs æggehvid* æggeblom* *æggehvide *æggeblomme* æggepulver* æggestand* helæg* albumin ovalbumin lysozym*
        """,
        """
        mayo* *mayo *mayo* mayonnais* *mayonnaise* majonæs* remoulad* *remoulade* bearnais* *bearnaise* béarnaise* hollandais* *hollandaise* aioli* *aioli* ajoli* marengs* *marengs* omelet* *omelet *omelett* frittata* carbonara* *carbonara pandekag* *pandekager *pandekage pancake* crepes quiche* tærte æbleskiv* tiramisu* brioche* *brioche lagkag* *lagkage *lagkagebund* sukkerbrødsb* brownie* *brownie* muffin* *muffin* cupcake* sandkag* formkag* drømmekag* banankag* gulerodskag* chokoladekag* citronkag*
        cæsar* caesar* cesar* ceasar* tatarsauc* tatar_sauc* tartar_sauc* tartarsauc* thousand_island* sandwich_spread sandwichspread* coleslaw* cole_slaw* kartoffelsal* kartoffel_sal* waldorf* burgerdressing* burger_dressing* hotdog_dressing flødebol* kransekag* makron* macaron macarons mazarin* klejne* donut* *donuts surimi* crabsticks crab_sticks quorn* lemon_curd* lemoncurd* advokat eggnog* æggesnaps boller_i_karry_ ranch*
        re:(?:skinke|reje|tun|karry|kylling|kyllinge|høns?e|makrel|lakse?|rosbif|russisk|italiensk|bacon|kalkun|skagens?|krabbe|sommer|peberrods|agurke_|frokost|pikant|chili)_?salat
        italiensk_salat russisk_salat rejesal* reje_sal* tunsal* tun_sal* karrysal* karry_sal* skinkesal* skinke_sal* hønsesal* hønse_sal* kyllingesal*_k baconsal* bacon_sal* makrelsal* makrel_sal* laksesal* lakse_sal* æggesal* kalkunsal* sommersal* krabbesal* skagensal* skagens_sal* sc_onion_ vafler *vafler vaffel* churros* bagværk_æg roulad* soufflé* souffle* panerings_æg kartoffelomelet* vaffelmix *vaffelmix kagecreme* vaniljecreme* custard* creme_brulee*
        dijonnaise* uovo ravioli* *ravioli tortellin* tortellon* girasoli* cookie_dough* re:(?:lakse?|spinat|porre|løg|skinke|kyllinge?|oste?|grøntsags|broccoli|asparges|tomat|svampe|kartoffel|fiske?|tun)tærte[a-zæøå]*
        ægnud* hellmann_s_real* hellmanns_real* hellmann_real* lasagneplade_frisk* lasagneplader_frisk* friske_lasagneplad* frisk_lasagneplad*
        frisk_pasta* pasta_frisk frisk_tagliatel* frisk_fettuc* frisk_pappardel* frisk_lasagne* friske_pasta* bernais* *bernaise*
        frisk_*pasta* friske_*pasta*
        """,
        """
        nudl* *nudler nudel* ramen* udon* gnocchi* tagliatel* tagliolini fettuc* pappardell* lasagnep* lasagneblad* fyldt_pasta* ravioli* tortellin* tortellon* paner* *paneret *panerede *panering nugget* *nuggets *schnitzel schnitz* cordon_bleu fiskepin* fiskefrikad* fiskebol* fiskekag* kødbol* boller_i_karry frikadel* *frikadeller *frikadelle farsbrød* farsere* *postej* pate *pate* *paté* medister*
        hvedebol* briochebol* fastelavnsbol* croissan* *croissant* wienerbrød* kringl* *kringle *snegle bagværk kage* *kage *kager cookie* *cookies småkag* kiks_choko kagemix* strudel* is flødeis *flødeis vaniljeis chokoladeis jordbæris hindbæris vaffelis nøddeis mandelis lakridsis nougatis pistacieis karamelis yoghurtis skyris dessertis økois softice* gelato* fromage* *fromage fromage risalamand*_ budding* dressing* *dressing dip* *dip dips vegetar* veggie* vegan_pålæg gyoza* *gyoza dumpling* forårsrul* tempura* kroket* *kroketter marcipan* nougat* konfekt* *fars sandwich* *sandwich wrap *wrap burger* *burger hotdogs måltidssalat* lasagne *lasagne tærte* *tærte *tærter falafel* *falafel færdigret* kikærtedeller *deller risotto_ moussaka* bouillon_æg chokoladebar_ skumfidus* likør*_æg pizza_carbonara tartelet* *krustader krustader goma* sushi* *salater pålægssal* *dips fiskefars fish_burger *pølsehorn*
        *mousse mousse*
        """,
        """
        re:\\w*(?:kvæg|læg|belæg)
        æggefri* *æggefri* eggfree egg_free eggless æggeplante* æggeblommefarve* æggebæger* æggedeler æggekoger æggeskærer æggeglas chokoladeæg* choko_æg *chokoladeæg påskeæg* marcipanæg* kinderæg nudelsauce nudlesauce risnudl* ris_nud* glasnud* glas_nud* konjac* isterning* is_terning* is_vand isvand* iste is_te sodavandsis* vandis* saftis* sorbet* issalat* iceberg* knust_is bearnaiseess* vaffelis_ isvafl* vaffeljern kageglas* kagepynt* marengs_uden vegansk* vegan* plantebas*
        """,
    ),
    "nuts": (
        """
        nød nødder *nød *nødder *nøddern* nødde* *nødde* mandel* mandler *mandler *mandel *mandel* hasselnød* valnød* cashew* *cashew* pistac* pistach* *pistacie* pekan* pecan* pecano* paranød* macadami* marcipan* *marcipan* nougat* *nougat* praline* *praline* gianduj* frangipan* almond* hazelnut* walnut* nut nuts mixed_nuts nøddeblanding* cedernød*
        """,
        """
        pesto* *pesto nutella* kransekag* makron* macaron macarons mazarin* baklava* risalamand* ris_a_la_* dukkah* duqqa* romesco* amaretti* snickers_mandel ferrero* rocher* toblerone* kornmo* mandelbund* florentin* daim* linser_kage granola_nød* nødd_ biscotti* cantuccin* turron* studenterhavre* trail_mix* anthon_berg*
        bueno* kinder_bueno* waldorfsalat* waldorf_salat* nocciolata*
        """,
        """
        muslien mysli* musli musliba* granola* *müsli chokolade* *chokolade* choko* konfekt* *konfekt *bar bars *bars barer *barer müslibar* proteinbar* cookie* *cookies brownie* *brownie* kage* *kage *kager småkag* kiks* muffin* *muffins is flødeis *flødeis vaniljeis chokoladeis jordbæris hindbæris vaffelis nøddeis mandelis lakridsis nougatis pistacieis karamelis yoghurtis skyris dessertis økois gelato* korma* tikka_masala* satay* pinjekern* pinje* peanuts jordnød* snackmix* snacks_mix *snackmix romkug* romkugler energibol* dadelbar* dadelkug* vegansk_ost vegansk_smøreost *drys kagedrys isdrys krokant* falafel_nød nakse plantedrik* ostekage* cheesecake* havrekug* havregrynskug* træstam* trøffelkug* chokoladetrøf* waldorf* kornfleks crunchy amaretto* likør*_m hvid_choko* karameller* donut* wienerbrød* kringl* fudge* æblekag* trifli* muesli* bananbrød* nøddefri_ studenterbrød* skildpadd*
        """,
        """
        muskat* *muskat* muskatnød* muskatblom* jordnød* *jordnødder *jordnød peanut* jord_nød* kokosnød* *kokosnød* kokos_nød* kokos* hjertenød* tigernød* tiger_nød* nøddefri* *nøddefri* nutfree nut_free coconut* donut* butternut* mandelkartof* mandel_kartof* mandelgav* mandarin* mandeler_hals nødvendig* nødråb nødhjælp nød_til nødtørft* risgrød_uden trøffelolie* trøffelmayo* trøffel_olie* trøffelchips* *trøffelolie sort_trøff* trøffelsalami* trøffelost* trøffel_mayo is_te iste isvand* isterning* is_terning* is_vand issalat* iceberg* knust_is sodavandsis* vandis* saftis* sorbet* mandelaroma_kunst chokoladebrun majskiks* riskiks* riskage* drysk* oregano_drys sesamdrys tangdrys dild_drys peberdrys salatdrys_frø vineddik* nøddebrun* nøddebrunet* ymerdrys_
        pebernød*
        """,
    ),
    "peanuts": (
        "peanut* *peanut* peanu jordnød* *jordnød* jord_nød* jordnøddesmør* arachis* chilinød* chili_nød* cocktailnød* cocktail_nød* wasabinød* bamba saltede_peanuts",
        "satay* sate saté* *satay* snickers* reese* reeses* gado_gado peanutbutter* m&m_peanut kung_pao*",
        """
        nødder *nøddeblanding nøddeblanding* nøddemix* *nøddemix cashewnød* cashew* mandler_ristede pesto* *pesto muslien mysli* musli musliba* granola* *müsli chokolade* *chokolade* choko* *bar bars *bars barer *barer müslibar* proteinbar* cookie* *cookies brownie* kage* *kage *kager snackmix* *snackmix snacks nougat* *nougat konfekt* studenterhavre* trail_mix* pad_thai* padthai* is_med_nød* nutella* energibol* muffin* kiks_choko* trifli* karameller* donut* wok_sauce* woksauce* thaisauce* thai_sauce* massaman* forårsrul* krokant* asiatisk_sauce*
        """,
        "peanutfri* jordnøddefri* *chokoladebrun*",
    ),
    "soy": (
        """
        soja* *soja* soya* *soya* soy soybean* tofu* *tofu edamame* miso* misosup* tempeh* shoyu* natto tamari tamaris* e322_soja
        """,
        """
        teriyaki* *teriyaki* hoisin* *hoisin* kikkoman* yakitori* *yakitori* goma* ponzu* sukiyaki* bulgogi* poke_sauce* ramen* plantefars* sojadrik* sriracha_mayo_ sushi_sæt* wok_sauce* woksauce*
        sort_bønnesauce* sorte_bønnesauce* black_bean_s*
        sensational_burger* sensational_* oumph* naturli_minced* naturli_hak* naturli_fars*
        """,
        """
        mayonnais* *mayonnaise* mayo* *mayo remoulad* *remoulade margarine* *margarine chokolade* *chokolade* choko* kiks* *kiks kage* *kage *kager brownie* cookie* *cookies *bar bars *bars barer *barer proteinbar* protein* vegetar* vegansk* vegan* veggie* plante* oumph* gyoza* dumpling* forårsrul* sushi* nudl* *nudler cupnudl* pølse* *pølser kødbol* frikadel* nugget* *nuggets færdigret* *marineret *marinerede marinade* *marinade bbq* barbecue* østerssauc* østerssovs* østers_sauc* worcest* pulled* dressing* *dressing donut* croissan* kebab* kimchi* karrysauce* wokret* asiatisk* poke_bowl* burgerbol* brødmix konfekt* nutella* aioli* margarin* *chips_med snack snacks fond_ bouillon_soja tikka_masala* surimi* mos_ *blanding_wok wokblanding_sauce*
        """,
        """
        sojafri* soyafri* iste is_te isterning* is_terning* isvand* sodavandsis* vandis* saftis* issalat* iceberg* sorbet* plantestert* planteskol* misoge* planteolie* planteskov eggplant aubergine* risnudl* glasnud* ris_nud* glas_nud* kokosdrik wokblanding* wok_blanding* plantain*
        """,
    ),
    "sesame": (
        "sesam* *sesam* sesame* tahin* *tahin*",
        "hummus* *hummus humus goma* gomasio* halva halwa* helva* zaatar* za_atar* furikake* dukkah* duqqa* everything_bagel* baba_ganoush* babaganoush* sesampast* montana_bol*",
        """
        burgerbol* burger_bol* burgerbun* burger_bun* bagel* knækbrød* knæk crackers *crackers grissini* *kernebrød* kernebrød* multikern* flerkorn* rugkernebr* fuldkornsbol* muslien mysli* granola* falafel* *falafel sushi* hoisin* teriyaki* wok_sauce* woksauce* poke* kiks* *bar bars *bars nudl* *nudler cupnudl* ramen* gyoza* *frøblanding frøblanding* salatdrys* bibimbap* bulgogi* yakitori* asiatisk* forårsrul* frømix* kernemix* *kerneblanding* rundstyk* tebirkes birkes* briochebol* måltidssalat* pitabrød*
        """,
        "sesamfri* risnudl* glasnud* ris_nud* glas_nud* hummusfri",
    ),
    "celery": (
        "selleri* *selleri* celery celeriac",
        """
        bouillon* *bouillon *bouillon* bouilion* fond *fond suppeurt* suppe_urt* suppevisk* suppe_visk* hønsekødssup* hønsekødsup* hønsesuppe* *hønsesuppe oksekødssup* oksekødsup* klar_suppe* grøntsagssup* aromat* waldorf* mirepoix* soffritto* suppejul* stockpot* bloody_mary rodfrugtsup* minestron*
        """,
        """
        suppe* *suppe *supper rodfrugt* *rodfrugter *rodfrugtmix krydderibl* *krydderi krydderi_ krydderim* allround* karry *karry karrypul* karry_pul* curry sauce* *sauce *saucer sovs* *sovs brun_* *skysauce sky færdigret* *gryderet* gryderet* pølse* *pølse *pølser *postej* pate* *pate* *paté* paté* remoulad* *remoulade* kødbol* frikadel* *frikadeller kødsovs* bolognes* *bolognese lasagne *lasagne lasagneb* lasagnett* ragu* nudl* *nudler cupnudl* ramen* marinade* *marinade *marineret *marinerede dressing* *dressing italiensk_salat kartoffelsal* kartoffelgrat* *chips_paprika taco_spice* taco_kryd* tacokryd* tikka_masala* risotto* vegetar* veggie* grøntsagsjuic* *grøntsagsjuice falafel* *fars *farsere* farsere* indbagt* nugget* nakkeb chili_con* chili_sin* gyros* kebab* medister* pulled* *dip dip
        """,
        """
        sellerifri* fondant* fondue* fjordfond bagfond telefond æblesauce* risnudl* glasnud* ris_nud* glas_nud* karrybland_ brun_farin* brun_ris brun_sukker brun_rasp brun_kandis brun_chok* brune_* sky_blue sovseko* saucepande* suppehorn* suppekød* suppehøn* suppeske* suppehøne* tomatsauc* tomat_sauc* tomatsovs* chokoladesauc* chokolade_sauc* karamelsauc* vaniljesauc* kirsebærsauc* kirsebær_sauc* jordbærsauc* sojasauc* sojasovs* fiskesauc* fiske_sauc* æblemos karryblade* sød_chili* sweet_chili* chilisauc* chili_sauc* koldskål* hyldebærsup* hyldebær_sup* frugtsup* frugt_sup* fondvand
        """,
    ),
    "mustard": (
        "sennep* *sennep* dijon* mustard* sennps*",
        "remoulad* *remoulade* piccalil* cæsar* caesar* cesar* ceasar* honningdressing* cremolat_ bretonsk_ hotdogdressing* hot_dog_dressing* rævesauc* karrysal* karry_sal* karrysalat",
        """
        mayo* *mayo mayonnais* *mayonnaise* aioli* *aioli dressing* *dressing vinaigret* karry* *karry curry* *curry garam_masala* masala* tikka* sylte* syltet* agurkesal* agurke_rel* agurker_syl* asie* cornichon* relish* pølse* *pølse *pølser leverpost* *postej* pate* *paté* marinade* *marinade marinere* *marineret *marinerede bbq* barbecue* bearnais* *bearnaise* hollandais* coleslaw* kålsalat* kartoffelsal* kartoffel_sal* *krydderi krydderibl* krydderim* taco_spice* *ketchup_curry curryketchup* curry_ketchup* spice_ketchup* sandwich* *sandwich burgerdress* burger burgere *burger burgers hotdogs hot_dogs sild sild* *sild *bidder skinkesal* tunsal* tun_sal* rejesal* reje_sal* karrysal* hønsesal* æggesal* italiensk_sal* russisk_sal* makrelsal* *salat_mayo gravad* gravlaks* rævesauc* glaseret_skinke hamburgerryg* suppe_med bouillon* færdigret* pulled* kødbol* frikadel* brun_sauce korma* vindaloo* worcest* *pålæg spegepøl* *spegepølse
        """,
        "sennepsfri* karryblade* sandwichost* sandwichsk* gravadør agurkesaft hamburgerrygsben karrygul rødkål",
    ),
    "fish": (
        """
        fisk *fisk fiske* *fisken fish laks lakse* *laks *lakse* laksen torsk* *torsk *torske* tun tunf* tuns* tunb* tunm* tunp* tunr* tun_* tuna* *tun sej sejfil* mørksej* lyssej* rødspæt* *rødspætte* skrubbe* ising* pighvar* slethvar* søtunge* rødtunge* tungefil* makrel* *makrel* sild* *sild *silde* brisling* ansjos* *ansjos* anchov* sardin* *sardin* kuller* kulmul* helleflynd* hellefisk* hoki hokif* langefil* ørred ørreder ørredf* *bueørred* havørred* søørred* bækørred* pangasius* tilapia* stenbider* kaviar* *kaviar* rogn *rogn *rognen løjrom* ørredrogn* havkat* havtask* ål åle* røget_ål sandart* aborr* karpe karper gedde* sværdfisk* dorade* havbars* havbras* bacalao* klipfisk* stokfisk* barramund* hornfisk* smelt ising surimi* crabsticks crab_sticks *multe red_snapper dashi* bonito* matjes* salmon* *salmon cod_fillet haddock
        sardel*
        """,
        """
        worcest* cæsardres* cæsar_dres* caesar_dres* caesardres* ceasar_dres* cæsar* caesar* ceasar* cesar_* nuoc_mam nam_pla *puttanesca* puttanesca* skagen* skagens* bouillabaisse* plukfisk* omega_3* omega3* sushi karrybidder* kryddersild* fiskesup* tramezzin*_tun taramas* kimchi_fisk
        worchester* worcestershire*
        """,
        """
        kimchi* karrypast* *karrypasta currypast* curry_past* karry_past* tom_yum* tom_kha* pad_thai* padthai* tapenad* paella* sushi* poke_bowl* risotto_frutti frutti_di_mare* måltidssalat* østerssauc* østerssovs* bbq_worcest* fiskefri_ spread_sandw kapers_anch salsa_verde gelatine* ramen* skaldyrss* skaldyrsm* oliven_med_ans* seafood*
        """,
        """
        tung tunge tunge* tunge_* tung_* oksetung* tune* tunes* tunel* tunnel* tung* tunfri *tunnel tungtvand fiskefri fiskefod* fisker fiskeri* fiskeben_ fisketorv* fiskersild fiskemand* fiskerest* guldfisk* sushiris* sushi_ris* sushi_ingefær sushiingefær* sushieddik* sushi_eddik* sushikryd* sushi_nori ålegræs silder silke* lakserød* makrelfri sejl sejr sejlgarn sejlad* sejt *sejt seje stun sejtr grogn skagenrød poke_og_sushi_ris fiskebandit* rognon* multebær* chokoladefisk* vingummifisk* laksko smelte* smeltet*
        """,
    ),
    "shellfish": (
        """
        rej rejer reje* *reje *rejer *rejer* *rejespyd rejesal* krebs *krebs krebsdyr* krebseh* krebsehal* krebseskj* hummer* *hummer *hummere krabbe* krabber *krabbe *krabber krabbek* langust* jomfruhum* scampi* *scampi skaldyr* *skaldyr* shrimp* prawn* *prawns krill* vannamei* tigerrej* crayfish lobster* crab_meat
        musling* *musling* østers *østers blækspr* *blæksprut* calamar* squid* octopus* snegle escargot* kammusl* vongole* vinbjergsnegl* scallop* oyster* oysters søsnegl* konksnegl* ottearm* sepia*
        """,
        """
        bisque* rejechips* krupuk* prawn_crack* frutti_di_mare* fruttidimare* seafood* østerssauc* østers_sauc* østerssovs* oystersauc* skagensal* skagen* toast_skagen tempurarej* bouillabaisse* moules*
        """,
        """
        paella* tom_yum* surimi* crabsticks crab_sticks karrypast* currypast* curry_past* karry_past* fiskesup* fiske_sup* pad_thai* sushi* poke_bowl* fiskesauc* dim_sum* gyoza_ kimchi* måltidssalat* forårsrul* xo_sauce* risotto_med_hav* fiskefrikad* fiskegrat* fisketært*
        """,
        """
        osterej* ostereje* østershat* *østershat* østers_hat* østerssvamp* kanelsnegl* *kanelsnegl* vaniljesnegl* chokoladesnegl* wienersnegl* pizzasnegl* ostesnegl* remonces* *rejernes hummus* rejse* rejsen krebsfri krebsens skagenrød sushiris* sushi_ris* sushi_ingefær* sushieddik* sneglehus* poke_og_sushi_ris østersøen østersø* kringlesnegle vindruesnegl_ kanel_snegle*
        golden_seafood*
        """,
    ),
    "molluscs": (
        """
        musling* *musling* østers *østers blækspr* *blæksprut* calamar* squid* octopus* snegle escargot* kammusl* vongole* vinbjergsnegl* scallop* oyster* søsnegl* konksnegl* ottearm* sepia* bløddyr* mussel* clam* mollusc*
        """,
        "østerssauc* østers_sauc* østerssovs* oystersauc* moules* frutti_di_mare* bouillabaisse*",
        "skaldyr* *skaldyr* seafood* paella* fiskesup* fiskesauc* sushi* rejer_vannam surimi* fisk_og_skaldyr xo_sauce* vannamei*",
        "østershat* *østershat* østers_hat* østerssvamp* kanelsnegl* *kanelsnegl* vaniljesnegl* chokoladesnegl* wienersnegl* pizzasnegl* ostesnegl* kanel_snegle* sneglehus* sushiris* sushi_ris* sushi_ingefær* sushieddik* poke_og_sushi_ris østersø* golden_seafood*",
    ),
    "lupin": (
        "lupin* *lupin*",
        "lupinmel*",
        "glutenfri_brød* glutenfri_mel* glutenfri_boll* glutenfri_bage* proteinbrød* protein_brød* lavkarbo* low_carb*",
        "lupinfri*",
    ),
    "sulphites": (
        "sulfit* *sulfit* sulphite* svovldioxid* vin *vin hvidvin* rødvin* portvin* rosevin* e220 e221 e222 e223 e224 e226 e227 e228 metabisulfit* disulfit* madlavningsvin*",
        """
        madeira* sherry* vermouth* marsala* gløgg* glögg* sangria* prosecco* cava champagn* cremant* crémant* lambrusco* shiraz* syrah* chardonn* sauvign* riesling* merlot* cabernet* pinot* malbec* tempranil* rioja* chianti* primitivo* zinfandel* garnach* grenach* ripasso* amarone* valpolic* montepulc* sangioves* soave* verdejo* bordeaux* bourgogn* beaujol* port_finish mousserend* rosin* *rosiner korender* sultana* *frugt*+tørre* *frugter+tørre* abrikos*+*tørre* figner+*tørre* tranebær+*tørre* mango+*tørre* æbler+*tørre* ananas+*tørre* sveske*+*tørre* pærer+*tørre* ferskn*+*tørre* tørrede_abrikos* tørret_frugt* tørrede_frugt* tørrede_fign* tørrede_svesk* tørrede_traneb* soltørrede_abrik*
        cider* *cider
        balsamic* *balsamico*
        """,
        """
        vineddik* *vineddike* *eddike_æbl æblecider* syltet* sylte* asie* cornichon* agurkesal* drueagurk* relish* perleløg* rødbeder_syl* rødkål_gl sennep* *sennep* dijon* rejer_i_lage *rejer_i_lage frugtsnack* svesker* figner* citronsaft* citron_saft* limesaft* soltørred* kartoffelmos* kartoffelbåd* peberrod* capers muslien mysli* granola* chorizo* pølse* *pølser spegepøl* salami* abrikos* dadler_udst* kapers* jordbærgrød frugtstang* frugtstæng* frugtbar* trail_mix* studenterhavre* vinsauc* vinaigret* coq_au_vin* boeuf_bourg* kokos_revet
        """,
        """
        svin* vildsvin* *svinekød*
        vin_gummi vingummi* vingumm* vinter* vindrue* vinde* vindmøl* vinge* *vinger *vinge sulfitfri* sukker_vin vinge_ vinsten* vinyl* alkoholfri_vin_ vinglas* gavin kevin provins calvin melvin vin_eddik* abrikosmarm* abrikos_marm* abrikossyltet* svinekød friske_abrik* friske_fign* figenmarm* frugt_tørrer vindsurf rosinsnegl*_uden
        """,
    ),
    "pork": (
        """
        svin svin* vildsvin* ungsvin* frilandssvin* *svinekød* svinekød* gris grisen grise* *gris *grise* bacon* *bacon* skinke* *skinke* flæsk* *flæsk* flæskesvær* medister* *medister sparerib* spare_rib* ribben* nakkekot* nakkefil* nakkesteg* kotelet* *kotelet* mørbrad* *mørbrad* pancett* guancial* prosciut* *prosciutto serrano* parmaskin* hamburgerryg* kamsteg* *kamsteg svinekam* kamfilet* kassler* spæk *spæk lardo speck pork* pulled_pork grisetæ* ham mørbradbøf* iberico_skin* jamon* patanegra pata_negra schweinef* spansk_serrano
        """,
        """
        pølse *pølse pølser *pølser pølse* pepperoni* *pepperoni salami* salame* *salami chorizo* *chorizo leverpost* *postej postej pate* *pate paté* *paté* nduja* mortadel* coppa rullepøls* spegepøls* *spegepølse* bratwurst* kødboller *kødboller wiener wienere wienerpøls* frankfurter* knækpøls* bayersk* salsicci* salsicce* salciccia* hotdogs hot_dogs kødbol* frikadel* *frikadeller *frikadelle krebinet* karbonad* boller_i_karry carbonara* *carbonara char_siu porchett* blodpøls* finker sylteflæsk* grisesylt* hawaii* *hawaii diavola* capriccios* husblas* gelatin* *gelatine biksemad* fedtegreve* grevefedt svinefedt* tarteletfyld_ bayonnesk* sønderjysk_spegep* landskin* schwarzwäld* charcuteri* cocktailpøls* grillpøls* pølsemix* tyrolersk* chorizos farsbrød* forloren_hare
        sylte julesylte* *julesylte hjemmesylte* brændende_kærlighed
        cordon_bleu cordonbleu
        """,
        """
        ~kyllingepøls* ~kyllinge_pøls* ~kyllingpøls* ~kalkunpøls* ~kalkun_pøls* ~lammepøls* ~oksepøls* ~kalkunspege* ~kyllingespege*
        fars *fars hakkebøf* kebab* *kebab gyros* nugget* vingummi* skumfidus* matador_mix haribo* lakrids_ sky kødsovs* bolognes* *bolognese lasagne *lasagne ravioli* *ravioli tortellin* tortellon* fyldt_pasta* gyoza* dumpling* forårsrul* wonton* pålæg* *pålæg tapas* iberico gullasch_ gryderet* *gryderet færdigret* tærte sandwich* *sandwich måltidssalat* spaghetti_carb* hakket_kød hk_kød kødfars* medaljon* ribs_bbq gule_ærter_m calzone* ramen* burger_bacon pizza_ bao* schnitzel* *schnitzel fedt_stege fløde_karam_ wrap_ pulled* gratin_ karamel_gel panna_cotta* cordon_bleu cordonbleu grønlangkål_m skipperlabsk* hotdog kartoffelsal*_b
        blandet_kød* hakket_blandet*
        """,
        rf"""
        re:(?:{_POULTRY}|{_GREEN}|{_SEA}|okse_?|kalve_?|hjorte|struds)[a-zæøå]*?{_MINCED}
        re:[a-zæøå]*(?:kylling|kalkun|okse|lamme|kalve|lakse|fiske|torske|vegetar|vegansk|plante)[a-zæøå]*(?:bacon|skinke|pølser?|kotelet|koteletter|mørbrad|spegepølse|salami|medister|fars|postej|pate|paté|frikadeller?|gelatine)
        re:{_VEGAN}[a-zæøå]*
        re:{_MINCED}_af_(?:kylling|kalkun|okse|lam|laks|fisk|torsk|kalv)\w*
        grissini* grisk* pølsebrød* pølse_brød* pølsehornsdej pølsehorn_dej pølsehornsd* bacon_chips_smag baconkryd* bacon_smag baconsmag* wienerbrød* wiener_brød* wiener_schnitz* wienerschnitz* wienerstang* wienermelang* wiener_kage mørbradslag* sandwich_spread sandwichspread* sandwichagurk* sandwichbr* sandwich_br* sandwichbol* sandwich_bol* pålægschok* pålægs_chok* pålægssal_uden hotdog_ketchup hotdogketchup hotdogbrød* hotdog_brød* hot_dog_brød* hotdog_dressing* hotdogdressing* hotdog_agurk* torskelever* oksegelat* fiskegelat* kyllinge_lever nakkepude* hamp* hamburger hamburgerb* hampe* shampoo* spækbræt* spækbrædd* speculoos* speculaas*
        ribbenssteg_lam oksefars* pizzadej lammekot* kalvekot* oksemørbr* kalvemørbr* lammemørbr* dyremørbr* krondyr*mørbrad rådyr*mørbrad grisehale_slik svinge* frankfurter_kranz mandelgris marcipangris* marcipan_gris* skumgris pastakryd* svinemøl* lasagnepl* lasagne_pl* bolognesekryd* bayerskøl bayersk_øl frikadellekryd* kødboller_vegan ferskskinkefri strimmel kødbolle_mix* kødbollemix* kødbollekryd* flæskestegskryd* carbonara_vegan gelatinefri* postej_vegan
        chili_con_carne_*
        tarteletfyld_høns* tarteletfyld_kylling* tarteletfyld_asparges* tarteletfyld_vegetar*
        """,
    ),
    "beef": (
        """
        okse* *okse* okser bøf *bøf bøffer *bøffer bøffen hakkebøf* entrecot* ribeye* rib_eye* cuvett* culott* *culotte roastbeef* roast_beef* rosbif* rostbeef* *rosbif* oksesteg* kalv kalve* *kalv kalven steak* *steak *steaks pastrami* corned_beef beef* *beef tyksteg* tykkam* højreb* tyndsteg* oksein* flanksteak* flank_steak* tbone* t_bone* hereford* black_angus angus* wagyu* simmental* kvæg *kvæg ungkvæg* ungokse* bresaol* osso_buc* ossobuc* spidsbryst* tatar oksehal* oksetung* oksekæb* sirloin* tomahawk* tournedos* chateaubriand* porterhouse* veal minute_steak onglet* rump_steak striploin* mørbradbøf_okse culottesteg* kalvelev* burgerbøf* tafelspitz*
        """,
        """
        bolognes* *bolognese kødsovs* *kødsovs chili_con_carne cheeseburger* hamburger hamburgere gullasch* gulasch* gulyas* stroganoff* *stroganoff boeuf* bourguignon* lasagne *lasagne oksebouil* hakkedreng* smashburger* smash_burger* burgerbøffer biksemad_okse
        bøfsandwich* osteburger* forloren_hare* skipperlabsk* labskovs*
        """,
        """
        cocktailpøls* hotdog_pølse* wienerpøls* grillpøls* pølser pølse wiener* kebab* *kebab gyros* hakket_kød hk_kød kødbol* boller_i_karry biksemad* frikadel* frikadeller karbonad* spegepøls* *spegepølse salami* pepperoni* chorizo* leverpost*_ tacofyld* burger burgere burgers gryderet* *gryderet færdigret* carpaccio* fars kødfars* kødstrim* blandet_kød* hakket_blandet* bouillon bouillonterning* fond sky brun_sauce* brun_sovs* champignon_sauce gelatine* gelatin* ravioli* tortellin* gyoza* moussaka* pulled* vingummi* *partypølser partypøls* medister* nduja* wok_ret pita_med_kød shawarma* schnitzel* osteburger*
        ~bolognese_sauc* ~bolognesesauc* ~dolmio*
        """,
        rf"""
        re:(?:{_POULTRY}|{_GREEN}|{_SEA}|svine_?|grise_?|struds|hjorte|dådyr|rådyr|krondyr|bacon|skinke|medister|hvidløgs)[a-zæøå]*?{_MINCED}
        re:{_VEGAN}[a-zæøå]*
        bøftomat* bøf_tomat* beeftomat* bøfløg bøf_løg bøfkryd* bøf_kryd* bøffer_af_gris steakkryd* steak_kryd* steakhouse* steak_house* steakfrit* steakpeber steaksauce* kalvedans kalvehave* laksetatar* tuntatar* tatarsauc* tatar_sauc* tatar_af_laks tatar_af_tun hamburgerryg* hamburgerb* hamburger_b* hamburger_ryg* hamburgerdress* lasagnepl* lasagne_pl* lasagneblad* lasagne_blad* bolognesekryd* lasagnekryd* mandelgris mørbradbøf* svinestea* burgerbol* burger_bol* burgerdress* burger_dress* burgerost burger_slic* fondant* fondue* kødbollekryd* kyllingebouil* grøntsagsbouil* hønsebouil* svampebouil* fiskebouil* kyllingefond hønsefond andefond fiskefond grøntsagsfond svampefond kylling*_bouil* grøntsags_bouil* hønse_bouil* fiskegelat* gelatinefri*
        chili_con_carne_kryd* chili_con_carne_bland* chili_con_carne_mix* nakkesteak* re:steaks?_af_(?:svin|gris|kylling|kalkun)[a-zæøå]* svinestea*
        """,
    ),
    "bird": (
        """
        kylling* *kylling* kyl høne hønen høns høns* *høns høne* hønse* *hønse* kalkun* *kalkun* and andebr* andel andela_ andelår* andest* andefi* andeco* andefond* andefedt* andekød* andelev* andrillett* hel_and unghøne* unghane* poussin* gås gåse* foie_gras confit_de_canard vagtel vagtler perlehøn* due_bryst fasan* struds* chicken* *chicken* turkey* duck* lam lam_* lamme* *lam *lammet lammek* lamb* vildt vildt* rådyr* hjort* krondyr* dådyr* dyrekøl* dyrery* vildsvin* kanin* hare harer_ kænguru* hestekød* elgkød* rensdyr* kød *kød kødet kød* meat meat* carne* lever levere *lever nyrer hjerter kyllingevinge* vinger hotwings hot_wings wings animalsk* dyrefedt*
        kyling* kylinge*
        """,
        """
        fars *fars kebab* *kebab gyros* shawarm* döner doner durum_kebab nugget* *nuggets schnitzel* *schnitzel pålæg wienerschnitz* pulled* *postej* pate* *pate* paté* *paté* sky boller_i_karry *frikadeller frikadel* biksemad* skipperlabsk* labskovs* tarteletfyld* tartelet_m* høns_i_aspar* cordon_bleu cordonbleu coq_au_vin hachis farsere* farsbrød* kødbol* bolognes* pølse *pølse pølser *pølser
        sylte osteburger* bøfsandwich*
        gyoza* *gyoza
        """,
        """
        bouillon* *bouillon* fond *fond bouilion* suppe_ pålæg* *pålæg ravioli* tortellin* fyldt_pasta* gyoza* dumpling* forårsrul* wonton* ramen* paella* måltidssalat* færdigret* gryderet* *gryderet wrap *wrap sandwich* *sandwich sky_ brun_sauce* brun_sovs* burger burgere *burger cupnudl* vingummi* skumfidus* tapas* tærte chili_con_* samos* pirog* empanad* tikka_masala* butter_chicken_ rillett* *suppe *steg risotto_ wokret* wok
        ~bolognese_sauc* ~bolognesesauc* ~dolmio*
        """,
        rf"""
        re:(?:{_GREEN}|{_SEA}|frugt|kokos|pulp|aubergine|ananas|tomat|avocado|citron|appelsin|græskar|melon)[a-zæøå]*?{_MINCED}
        re:{_VEGAN}[a-zæøå]*
        re:{_MINCED}_af_(?:laks|fisk|torsk|linse|svampe|kikært|bønne)\w*
        kødfri* *kødfri* kødtomat* kød_tomat* kødløs* kødnål* kødkryd* kød_kryd* kødben_hund kødrand* torskelev* torske_lever lakselever grøntsagsbouil* grønsagsbouil* grøntsags_bouil* grøntsag*_bouil* svampebouil* fiskebouil* fiske_bouil* hummerbouil* grøntsagsfond* grøntsags_fond svampefond* fiskefond* hummerfond* muslingefond fondant* fondue* leverandør* leveret leveres levering* pålægschok* pålægs_chok* vinger_af_blomkål blomkålswing* blomkåls_wing* vildris* vild_ris vildtlev* *vildt_laks andel andels* andelsg* anden andet andre andengrad* lampe* lamel* lammeuld* lambrus* lambada hareskov* harer hjortetak* duetorv kyllingekryd* kylling_kryd* grillkryd* kebabkryd* kebab_kryd* kebabdress* gyroskryd* gyros_kryd* kebabsauc* vegetarisk* vegetar* hjerter_salat artiskokhjer* palmehjer* salathjer* hjertesal* romainehjert* lakridshjerter pastagryd_ laksefars* torskefars* fiskefars*
        kødsnor* kødhammer kødtermom* chili_con_carne_*
        butter_chicken_sauc* chicken_tikka_sauc* tikka_chicken_sauc*
        hvid_kanin*
        høns_æg* hønse_æg* hønseæg* hønsæg* høne_æg* fritgående_høns* skrabe_høns* skrabehøns* frilands_høns* gyoza_grønt* gyoza_grøn* gyoza_vegetar* gyoza_veg* grøntsags_gyoza* grøntsagsgyoza* vegetar_gyoza* veggie_gyoza* vegetargyoza*
        """,
    ),
    "honey": (
        "honning* *honning* honey* gelatin* *gelatine* husblas* bivoks* karmin* carmin* shellak* shellac* cochenil* e120 e901 e904 animalsk*",
        "skumfidus* marshmall* panna_cotta* pannacotta* vingummi* fromage* isinglass* honeycomb* matador_mix*",
        "lakrids* haribo* bolsje* *bolcher slik* karamel* granola* muslien mysli* nougat* surimi_ *bar bars barer hvid_vin_",
        "honningmelon* honning_melon* honeydew* honning_blomst honningfri* honningkrukk* gelatinefri* vegetabilsk_gel* re:vegansk?e?t?\\w* slikasp* slikkep*",
    ),
    "spicy": (
        """
        chili* *chili* chilli* jalapen* *jalapen* sriracha* cayenn* sambal* harissa* stærk stærke stærkt ekstrastærk* tabasco* habaner* wasabi* chipotl* piri_piri peri_peri piripiri gochujang* gochugaru* hot hot_sauce* spicy *spicy ghost_pepper* carolina_reap* scotch_bonnet* bird_eye pili_pili
        """,
        """
        diavola* vindaloo* kimchi* nduja* arrabbia* arabbiat* karrypast* *karrypasta currypast* curry_past* karry_past* jerk* tom_yum* buffalo* szechuan* sichuan* dan_dan* mapo* hotwings hot_wings madras_curry harissa_
        """,
        """
        karry *karry madras* chorizo* taco_spice* tacokryd* taco_kryd* tikka* chili_con* chili_sin* chilisin* pepperoni* tex_mex* texmex* enchil* fajita* burritokryd* cajun* bbq_hot garam* masala* peber_spege* salsa* tacosauc* taco_sauc* wokret* pad_thai* ramen* nacho* doritos* kidney*chili* sød_chili* sweet_chili* sødchili* mild_chili* milde_chili* peberfrugt_spids ingefærshot* salami_stærk peberrod*
        """,
        """
        re:(?:sød|søde|sødt|sweet|mild|milde|mildt)_?chil\\w*
        chilifri* chilipeber_mild ingen_chili hotdog* hot_dog* hot_chocolate hot_choko* hotel hot_pot stærkt_tilb* chili_cheese* sweet_hot_ karryblade*
        """,
    ),
}  # fmt: skip

# Meat and dough known by the cut or the dish, not by the animal or the butter (r3mad: a
# family without beef was sold PICANHA, one with a milk allergy PAIN AU CHOCOLAT). Read as
# the rest of the table: (the meat itself, what nearly always has it).
_FAMILIES: dict[str, tuple[str, str]] = {
    "beef": (
        """
        picanha* bavette* flankestea* flank_stea* flanksteg* brisket* oxtail* oksehale* bulgogi* short_rib* shortrib*
        skirt_steak* skirtsteak* hanger_steak* hangersteak* flat_iron* flatiron* denver_steak* tri_tip* tritip* chuck_roll*
        chuck_eye* chuck_steak* cuberoll* cube_roll* tenderloin* inderlår* yderlår* oksebryst* oksespidsbryst* oksetyksteg*
        oksefilet* kalvefilet* kalvebryst* kalvetyndsteg* kalveculotte* carne_asada* asada barbacoa* birria* biltong*
        beef_jerky* vitello* saltimbocca* tagliata* suadero* oksesuppekød* oksesuppe* oksehalesuppe* bøfsteak* boeuf*
        sauerbraten* rinderroulade* tafelspitz* rib_roast* prime_rib* roast_beef* chateaubriand* filet_mignon*
        flap_meat* flapmeat* skirt* rinder* hache haché steak_hache* galbi* kalbi* yakiniku* kobe kobe_beef*
        """,
        """
        rendang* beef_rendang* jerky* picadillo* cevapcici* cevapi* chevapchichi* pljeskavica* kalvekød*
        bulgogi_* gyudon* sukiyaki* shabu* pho_bo* bo_bun* bibimbap_bulgogi* stifado* goulash* gulasch*
        """,
    ),
    "pork": (
        """
        carnitas* tonkatsu* porchett* lechon* lechón* cochinita* chashu* char_siu* charsiu* siu_yuk* siuyuk* pork_belly*
        porkbelly* svinebryst* sideflæsk* schweinshax* eisbein* leberkäs* leberkase* leberkaese* culatello* capocollo*
        capicola* sobrasada* chicharr* torresmo* svinekæb* grisekæb* svineskank* svinemørbrad* svinekotelet* ribbenssteg*
        flæskesteg* stegeflæsk* nakkekam* svinekam* grisekam* krustade_flæsk* pulled_pig* tonkotsu* kakuni* butadon* buta_don*
        baby_back* babyback* thüringer* thuringer* chipolata* cervelat* landjæger* bigos schweine*
        """,
        """
        weisswurst* weißwurst* bratwurst* salchich* fuet* kabanos* cabanossi* chorizo* amatrician* cassoulet* choucroute*
        banh_mi* bánh_mì* katsu_sando* rillettes* frikadeller* morcilla* butifarra* currywurst* pølsehorn*
        jagtpølse* landpølse* gammeldags_pølse* grillpølse* skinkesteg* juleskinke* hamburgerryg* skinkesalat*
        """,
    ),
    "milk": (
        "",
        """
        croissan* *croissant* pain_au* pain_aux* wienerbrød* *wienerbrød spandauer* *spandauer tebirkes* frøsnapper*
        kringle* *kringle kouign* butter_cookie* butterkiks* shortbread* madeleine* financier* danish_pastry* cinnamon_roll*
        kanelstang* kanelsnurr* kammerjunker* eclair* éclair* vandbakkels* profiterol* crepe* crêpe* croque_* scones* scone
        arme_riddere* pain_perdu* fastelavnsbol* flødebolle_m* cremeboll* cremebolle* gorgonzola* brie* lagkage* *lagkage
        hindbærsnit* napoleonshat* othello* sarah_bernhardt* sarahbernhardt* kartoffelkage* studenterbrød*
        fudge* *fudge
        """,
    ),
}
# r4mad: each name missed, with its kin (the same thing by other names, in other languages).
_FAMILIES |= {
    "egg": (
        "",
        """
        eggedosis* æggedosis* æggetoddy* pavlova* *pavlova* marengsbund* paska *paska kulich* kulitj*
        zabaglione* zabaione* sabayon* flan *flan creme_caramel* crème_caramel* karamelrand* æggekage*
        *æggekage shakshuka* chakchouka* tamagoyaki* tamago omurice* egg_fried_rice* challah* hallah*
        """,
    ),
    "peanuts": (
        "erdnuss* *erdnuss* erdnüss* *erdnüsse cacahuete* cacahuète* cacahuate* arachide* groundnut*",
        "pindakaas* pinda* kacang* sambal_kacang* mafé maafe* satesauce* satésauce*",
    ),
    "fish": (
        """
        kipper* *kippers bloater* buckling* bokkels* lutefisk* lutfisk* rakfisk* surströmming* surstrømming*
        rollmops* boquerones* anjovis* gravlax* *gravlax baccalà baccala* bacalhau* stockfish* bottarga*
        botarga* pollock* whitebait* sprotte* katsuobushi* gefilte*
        """,
        "colatura* garum* brandade* taramasalata* fiskeboller*",
    ),
    "shellfish": (
        """
        gambas *gambas gamba gamberi* gamberett* gambero* langostino* langoustine* camaron* camarão*
        camarao* crevette* ebi ebiten* krabbeklo* krabbeklør* hummerhal* king_crab* kingcrab* snow_crab*
        taskekrabbe* kongekrabbe*
        """,
        "",
    ),
    "gluten": (
        "",
        """
        fregola* *fregola ptitim* risoni* stelline* acini_di_pepe* kritharaki* fideo* fideua*
        fideuà* tarhana* trahana* nokedli* pelmeni* varenik* manti khachapuri* börek* burek* borek*
        lahmacun* pide simit* matzo* matzah* matza* roti paratha* parotta* bhatura* kulcha*
        """,
    ),
}
for _rule, (_is, _has) in _FAMILIES.items():
    _was = _TABLE[_rule]
    _TABLE[_rule] = (f"{_was[0]} {_is}", f"{_was[1]} {_has}", *_was[2:])

# r5mad: the 14 allergens by their German names (Lidl, Netto and the border shops sell them
# so), and Danish names missed, each with its kin. (the food itself, what nearly always has
# it, what only looks so: "Kokosmilch", "Buchweizen", "Zimtschnecke", "Muschelnudeln").
_KIN: dict[str, tuple[str, str, str]] = {
    "gluten": (
        """
        weizen* *weizen* dinkel* *dinkel* roggen* *roggen* gerste* *gerste hafer* *hafer mehl *mehl
        mehl_* griess* *griess paniermehl* semmel* mannagryn* *mannagryn mannagrød* *mannagrød
        """,
        """
        tabbouleh* tabouleh* tabboule* taboule* tabouli* *quiche *quicher brezel* *brezel brötchen*
        *brötchen brot *brot *brote knödel* nudeln *nudeln eiernud* spätzle* *spätzle
        maultasche* raspet *tortellon* *tortellin* *cappelletti *agnolotti *girasoli *mezzelune
        """,
        """
        buchweizen* re:(?:mandel|mais|reis|kokos|lupinen|kichererbsen|buchweizen|kartoffel|soja|tapioka|nuss|erdnuss|hasel|linsen|erbsen|bananen|johannisbrotkern|guarkern|fisch|knochen)_?mehl\\w*
        reisnudel* glasnudel* maisnudel* *_raspet raspet_*
        re:(?:majs|ris|kikærte|linse|ærte|bønne|edamame|sojabønne|boghvede|quinoa)past[a-zæøå]*_(?:penne|fusilli|spaghetti|spagetti|farfalle|tagliatelle|rigatoni|linguine|makaroni|macaroni|tortiglioni|conchiglie|skruer|elbows)
        """,
    ),
    "milk": (
        """
        milch* *milch *milch* sahne* *sahne *sahne* käse* *käse *käse* *butter buttermilch* butterschmalz*
        butterkäse* butterkeks* butterkuchen* butterzopf* joghurt* *joghurt*
        quark* *quark schmand* *schmand rahm *rahm sauerrahm* schlagobers* molke* buttermilch*
        """,
        "*quiche *quicher käsekuchen* *käsekuchen milchschokolade* *milchschokolade*",
        """
        re:(?:kokos|mandel|hafer|soja|reis|cashew|hasel|nuss|erdnuss|pflanzen|vegan|dinkel|erbsen)_?(?:milch|sahne|joghurt|käse|butter|quark|drink)\\w*
        milchsäure* *milchsäure* erdnussbutter* *erdnussbutter* nussbutter* *nussbutter* kakaobutter* *kakaobutter*
        butternut* butterbohne* butterfly*
        """,
    ),
    "egg": (
        """
        ei eier eier* *eier eigelb* eiweiss* eiklar* vollei* eiernud* *eiernud*
        """,
        """
        kokostop* *kokostop* *makron* *makroner *marengs* *kyskager *flødebol*
        *quiche *quicher spätzle* *spätzle schaumkuss* schaumküsse* *schaumkuss* tortilla_de_patata*
        tortilla_espan* tortilla_española* spansk_tortilla* spanish_tortilla* eierlikör* *eierlikör
        """,
        "eierfrei* eifrei* *eierfrei* osterei_schoko* schokoei* schoko_ei* *schokoeier",
    ),
    "nuts": (
        """
        nuss nüsse *nüsse *nusskern* nusskern* haselnuss* *haselnuss* walnuss* *walnuss* paranuss* *paranuss*
        pekannuss* *pekannuss* cashewnuss* cashewkern* *cashewkern* macadamianuss* pistazie* *pistazie*
        nussecke* *nussecke* nussmisch* nussnougat* nusscreme* *nusscreme* nussmus* nussschnecke* mandeln
        *mandeln mandelkern* gemahlene_mandeln
        """,
        "raffaello* *raffaello",
        "muskatnuss* *muskatnuss* kokosnuss* *kokosnuss* erdnuss* *erdnuss* erdnüsse* *erdnüsse",
    ),
    "peanuts": (
        "planters planters_*",
        "",
        "",
    ),
    "fish": (
        """
        fisch *fisch fisch* *fischfilet* hering* *hering *heringe thunfisch* *thunfisch* lachs* *lachs *lachse
        *lachsfilet* forelle* *forelle *forellen makrele* *makrele *makrelen kabeljau* scholle* rotbarsch*
        zander* sardelle* *sardelle* sardine* bückling* sprotten seelachs* alaska_seelachs* stockfisch*
        skrei *skrei skreifil* *skreifilet* skreiloin* brosme* *brosme hvilling* *hvilling lubbefil* rødfisk*
        """,
        "",
        """
        tintenfisch* *tintenfisch* fiskekrydderi* fiske_krydderi* *_fiskekrydderi
        fischgewürz* fisch_gewürz* lachsfarb* fischers*
        """,
    ),
    "shellfish": (
        """
        garnele* *garnele* *garnelen krebsfleisch* *krebsfleisch* flusskrebs* *krebse languste* hummerfleisch*
        krabbenfleisch* nordseekrabbe* muschel* *muschel* *muscheln auster* *austern* tintenfisch* *tintenfisch*
        kalmar* oktopus* *oktopus* weinbergschnecke* *weinbergschnecke*
        """,
        "austernsauce* *austernsauce",
        """
        rejekrydderi* reje_krydderi* *_rejekrydderi krabbengewürz* muschelnudel* muschelpasta* muslingepasta*
        muslinge_pasta* *muslingepasta* muslingeskal_pasta* muscheln_aus_schokolade* schokomuschel*
        *schokomuschel* austernpilz* *austernpilz* auster_pilz*
        """,
    ),
    "molluscs": (
        """
        muschel* *muschel* *muscheln auster* *austern* tintenfisch* *tintenfisch* kalmar* oktopus*
        *oktopus* weinbergschnecke* *weinbergschnecke* sepia* pulpo* polpo*
        """,
        "austernsauce* *austernsauce",
        """
        muschelnudel* muschelpasta* muslingepasta* muslinge_pasta* *muslingepasta* muslingeskal_pasta*
        schokomuschel* *schokomuschel* austernpilz* *austernpilz* auster_pilz*
        """,
    ),
    "celery": (
        "sellerie* *sellerie* stangensellerie* knollensellerie*",
        "suppegrønt* *suppegrønt suppengrün* *suppengrün suppengemüse* *suppengemüse",
        "",
    ),
    "mustard": (
        "senf *senf senfk* senfsaat* senfmehl* senfsauce*",
        "senfgurke*",
        "",
    ),
    "soy": (
        "",
        "kecap* ketjap* kecap_manis* ketjap_manis*",
        "",
    ),
    "lupin": (
        "tremoço* tremoco* lupinenmehl* lupine* *lupinen*",
        "",
        "",
    ),
}
for _rule, (_is, _has, _no) in _KIN.items():
    _was = _TABLE[_rule]
    _TABLE[_rule] = (f"{_was[0]} {_is}", f"{_was[1]} {_has}", _was[2], f"{_was[3]} {_no}")
# What is made for the dish is no meat: "TONKATSU SAUCE", "BULGOGI MARINADE". Bavette is
# a pasta too ("BAVETTE N.13").
_SAUCED = (
    r"_?(?:sauc|sovs|kryd|marinad|seasoning|rub|glaze|dressing|mix|past|spice|krydder|sirup)\w*"
)
_DISHES = {
    "beef": "bulgogi|picanha|birria|barbacoa|carne_asada|asada|brisket|gyudon|sukiyaki|shabu_?shabu|"
    "rendang|stifado|goulash|gulasch|jerky|biltong|boeuf|bourguignon|steak|tagliata",
    "pork": "tonkatsu|katsu|char_?siu|chashu|carnitas|pulled_pork|porchetta|cochinita|pibil|lechon|kakuni",
}
for _rule, _stems in _DISHES.items():
    _was = _TABLE[_rule]
    _TABLE[_rule] = (*_was[:3], f"{_was[3]} re:(?:{_stems}){_SAUCED}")
_TABLE["beef"] = (
    *_TABLE["beef"][:3],
    f"{_TABLE['beef'][3]} bavette_n* bavettine* bavette_pasta* pasta_bavette*",
)

# What a rule is made up of: something made without milk still has the rest in it.
_OF: dict[str, tuple[str, ...]] = {
    "lactose": ("milk",),
    "meat": ("bird", "pork", "beef"),
    "animal_products": ("bird", "pork", "beef", "fish", "shellfish", "egg", "milk", "honey"),
}
RULES = (*(rule for rule in _TABLE if rule not in ("bird", "honey")), *_OF)

# What the whole thing says about itself, and what it then hasn't got in it.
_CLAIMS: tuple[tuple[str, frozenset[str]], ...] = tuple(
    (fold_pattern(words), frozenset(rules.split()))
    for words, rules in (
        (
            r"gluten[ -]?fri\w*|gluten[ -]?free|cøliaki\w*|af (?:ris|majs|boghvede|kikærte)\w*",
            "gluten",
        ),
        (r"laktose[ -]?fri\w*|lactose[ -]?fri\w*|lacto[ -]?free|laktose[ -]?free", "lactose"),
        (r"mælke?(?:protein)?[ -]?fri\w*|mejerifri\w*|dairy[ -]?free", "milk lactose"),
        (r"ægge?[ -]?fri\w*|egg[ -]?free", "egg"),
        (r"nødde[ -]?fri\w*|nut[ -]?free", "nuts"),
        (r"(?:jordnødde|peanut)[ -]?fri\w*", "peanuts"),
        (r"soj?ya?[ -]?fri\w*", "soy"),
        (r"sesamfri\w*", "sesame"),
        (r"sellerifri\w*", "celery"),
        (r"sennepsfri\w*", "mustard"),
        (r"sulfitfri\w*|usvovle\w*", "sulphites"),
        (r"lupinfri\w*", "lupin"),
        (r"kødfri\w*|vegetar\w*|veggie", "bird pork beef fish shellfish molluscs"),
        (
            r"vegansk?e?t?|vegan\w*|plantebaser\w*|100 ?% plante\w*|plantefars|plantehak|naturli|oatly|alpro|violife|oumph|vemondo|plantekøkkenet|dyrefri\w*",
            "bird pork beef fish shellfish molluscs egg milk lactose honey",
        ),
    )
)
_CLAIM_WORDS = re.compile(rf"\b(?:{'|'.join(words for words, _ in _CLAIMS)})\b")
_MAYBE_CLAIM = re.compile(r"\b(?:kan|evt|eventuelt|gerne|eller)\b")

# The allergen by its own name, as it is said after "uden" and in the family's own words.
NAMES: dict[str, str] = {
    "gluten": "gluten hvede hvedemel hvedegluten glutener cøliaki cøliaker cøliakere",
    "lactose": "laktose lactose mælkesukker laktoseintolerans laktoseintolerant",
    "milk": "mælk mælkeprotein mælkeproteiner mælkeprodukt mælkeprodukter mejeriprodukter komælk mælkeallergi mejeri kasein",
    "egg": "æg ægge æggehvide æggehvider ægallergi æggeallergi hønseæg",
    "nuts": "nød nødder nøden nødderne trænødder nøddeallergi",
    "peanuts": "jordnød jordnødder peanut peanuts jordnøddeallergi peanutallergi",
    "soy": "soja soya sojabønner sojaprotein sojaallergi",
    "sesame": "sesam sesamfrø sesamallergi",
    "celery": "selleri knoldselleri bladselleri selleriallergi",
    "mustard": "sennep sennepsfrø sennepsallergi",
    "fish": "fisk fiskeprotein fiskeallergi",
    "shellfish": "skaldyr krebsdyr skaldyrsallergi",
    "molluscs": "bløddyr",
    "lupin": "lupin lupiner",
    "sulphites": "sulfit sulfitter svovl svovldioxid sulfitallergi",
    "pork": "svin svinekød gris grisekød flæskekød",
    "beef": "okse oksekød okser",
    "bird": "kød fjerkræ",
    "meat": "kød kødprodukter",
    "honey": "honning gelatine",
    "animal_products": "animalsk animalske",
    "spicy": "chili stærk stærke stærkt krydret",
}  # fmt: skip
NAME_OF: dict[str, frozenset[str]] = {}
for _rule, _words in NAMES.items():
    for _word in fold(_words).split():
        NAME_OF[_word] = NAME_OF.get(_word, frozenset()) | {_rule}
NAME_OF["mælk"] |= {"lactose"}

# ------------------------------------------------------------------ reading a text

_TOKEN = re.compile(r"[a-zæøå0-9]+")
# What it is for isn't in it: "brød til kyllingen", "peber efter smag".
_FOR = re.compile(r"(?<=\w)\s+(?:til(?!\w)|efter (?:smag|behov)\b).*")
# What is looked at apart: "fløde (eller kokosmælk)" is cream too.
_BREAK = re.compile(
    r"[,/()+&;:|•·\[\]]|(?<=\w)\.\s|\b(?:eller|og|med|samt|evt|m|with)\b\.?|\bo\.?lign\b"
)
_SHORT = re.compile(r"\bm(?:/|\.(?=\w))")
_LESS = re.compile(r"\bu(?:/|\.(?=\w))\s*")
_WITHOUT = re.compile(r"\b(?:uden|fri for|ingen|indeholder ikke|ikke)\s+(?:tilsat\s+|tilsatte\s+)?")
_MORE = re.compile(r"\s*(,|og|eller|&)\s*([a-zæøå]+)")
_FREE_OF = re.compile(r"\b([a-zæøå]+)-fri(?:e|t)?\b")
_TRACES = re.compile(
    r"\b(?:kan (?:også )?(?:indeholde|forekomme)|spor af|may contain|traces of"
    r"|(?:produceret|fremstillet|pakket)\b[^.]{0,60}\b(?:håndterer|anvender|bruger|behandler|indeholder|forekommer))\b"
    r"(?:\s*:?\s*(?:små\s+)?(?:spor|rester)\s+af\b)?"
)
# "Kød- og grillkrydderi" is no meat.
_SEASONS = re.compile(r"\b[a-zæøå]+-\s+(?:og|eller)\s+(?=[a-zæøå]*(?:krydderi|dressing|glasur)\b)")


_FREE_WORD = re.compile(r"\b([a-zæøå]{3,})fri(?:e|t)?\b")


def _free_word(found: re.Match[str]) -> str:
    """A word that says it is free of a food, written as one ("rejefri", "skaldyrsfri"):
    without that food, as "reje-fri" is. A claim ("glutenfri") stays one, and a word that
    only ends so ("pomfrit") isn't one."""
    word, stem = found[0], found[1]
    if _CLAIM_WORDS.fullmatch(word):
        return word
    for name in (stem, stem[:-1] if stem.endswith("s") else ""):
        if name and (name in NAME_OF or _is_food(name)):
            return f"uden {name}"
    return word


@lru_cache(maxsize=4096)
def _is_food(word: str) -> bool:
    """Is a word what a rule's food is, or has it (its own lists, not what is made of it)?"""
    return any(
        listed.single is not None and listed.single.fullmatch(word)
        for rule in _TABLE
        for listed in (_food(rule).is_, _food(rule).has)
    )


def clean(text: str) -> str:
    """A text as it is compared: one kind of letters, and nothing unseen in the words
    (a page's soft hyphens split "jord-nødder" where no one sees it)."""
    low = " ".join(fold(text).split())
    return _SEASONS.sub("", _LESS.sub("uden ", _SHORT.sub("med ", low)))


def tokens(text: str) -> list[str]:
    """The words of a text."""
    return _TOKEN.findall(clean(text))


_NEAR = 6  # the shortest word known misspelt
_LETTERS = re.compile(r"[a-zæøå]+")


def _less(word: str) -> set[str]:
    """A word with one letter left out, in every way."""
    return {word[:n] + word[n + 1 :] for n in range(len(word))}


def _one_off(word: str, other: str) -> bool:
    """Are two words the same but for one letter wrong, missing or too many, or two
    letters swapped?"""
    if word == other or abs(len(word) - len(other)) > 1:
        return word == other
    if len(word) == len(other):
        wrong = [n for n, (a, b) in enumerate(zip(word, other, strict=True)) if a != b]
        return len(wrong) == 1 or (
            len(wrong) == 2
            and wrong[1] == wrong[0] + 1
            and word[wrong[0]] == other[wrong[1]]
            and word[wrong[1]] == other[wrong[0]]
        )
    short, long = sorted((word, other), key=len)
    return short in _less(long)


class _Words:
    """One list of the table, ready to be looked in."""

    def __init__(self, text: str, join: bool = False) -> None:
        text = fold_pattern(text)  # the list is read as the text is: "saté*" is "satesauce"
        self.join = join  # what is in it: two words written apart may be one
        single, joined = [], []
        for word in text.split():
            if word.startswith("re:"):
                joined.append(word[3:])
            elif "+" in word:
                continue
            elif "_" in word.strip("_"):
                joined.append(
                    "".join(r"[^\W_]*" if c == "*" else re.escape(c) for c in word.strip("_"))
                )
            else:
                single.append(
                    "".join(r"\w*" if c == "*" else re.escape(c) for c in word.strip("_"))
                )
        self.single = re.compile("|".join(single)) if single else None
        self.joined = re.compile("|".join(joined)) if joined else None
        self.both = [
            tuple(re.compile(side.replace("*", r"\w*")) for side in word.split("+"))
            for word in text.split()
            if "+" in word and not word.startswith("re:")
        ]
        self.longest = 4 if joined else 1
        # Plain words, to know them misspelt by a letter: (stem, where it stands in a word).
        self.near: dict[str, dict[str, set[str]]] = {"=": {}, "<": {}}
        for word in text.split():
            stem = word.rstrip("*")
            if len(stem) < _NEAR or not _LETTERS.fullmatch(stem):
                continue
            where = "<" if word.endswith("*") else "="
            for key in (stem, *_less(stem)):
                self.near[where].setdefault(key, set()).add(stem)
        self.lengths = {
            where: sorted({len(stem) for stems in found.values() for stem in stems})
            for where, found in self.near.items()
        }

    def spans(self, words: list[str]) -> list[tuple[int, int]]:
        """Where its words stand: (first, after the last). In a list of what is in food,
        two words that are one when written together count as that one ("karry sauce")."""
        found = []
        for n, word in enumerate(words):
            if self.single is not None and self.single.fullmatch(word):
                found.append((n, n + 1))
            if (
                self.join
                and self.single is not None
                and n + 1 < len(words)
                and len(word) > 2
                and len(words[n + 1]) > 2
                and word.isalpha()
                and words[n + 1].isalpha()
                and not self.single.fullmatch(words[n + 1])
                and not self.single.fullmatch(word)
                and self.single.fullmatch(word + words[n + 1])
            ):
                found.append((n, n + 2))
            if self.joined is not None:
                for end in range(n + 1, min(len(words), n + 4) + 1):
                    if self.joined.fullmatch("_".join(words[n:end])):
                        found.append((n, end))
        return found

    def nearly(self, word: str) -> str:
        """The plain word of the list that a word is, but for one letter ("parmasan",
        "spagetti"): wrong, missing, one too many or two swapped."""
        if len(word) < _NEAR + 1 or not word.isalpha():
            return ""
        for where, index in self.near.items():
            for length in self.lengths[where] if where == "<" else (0,):
                for size in (length - 1, length, length + 1) if length else (len(word),):
                    if size < _NEAR or size > len(word):
                        continue
                    piece = word[:size]
                    for key in (piece, *_less(piece)):
                        for stem in index.get(key, ()):
                            # A slip is seldom in the first two letters, and the word is
                            # that word, not a longer one that begins nearly like it.
                            if (
                                stem[:2] == word[:2]
                                and len(word) <= len(stem) + 1
                                and _one_off(piece, stem)
                                and (where == "=" or piece[:-1] != stem[:-1])  # "cookin(g)"
                            ):
                                return stem
        return ""

    def together(self, words: list[str]) -> str:
        """Two words that say it together, wherever they stand ("ABRIKOSER / SOLTØRREDE")."""
        for one, other in self.both:
            if any(other.fullmatch(w) for w in words) and (
                first := next((w for w in words if one.fullmatch(w)), "")
            ):
                return first
        return ""


class _Food(NamedTuple):
    is_: _Words
    has: _Words
    may: _Words
    no: _Words
    most: _Words  # "~": no more than ``may``, though a word of ``has`` fits it too


@cache
def _food(rule: str) -> _Food:
    is_, has, may, no = _TABLE[rule]
    most = " ".join(w[1:] for w in may.split() if w.startswith("~"))
    return _Food(
        _Words(is_, True),
        _Words(has, True),
        _Words(may.replace("~", ""), True),
        _Words(no),
        _Words(most),
    )


_ONLY_SOUNDS = _Words(_COMMON)


@dataclass(frozen=True, slots=True)
class _Part:
    """A stretch of a text that is judged by itself."""

    words: tuple[str, ...]
    free: frozenset[str]  # the rules it says it keeps
    plain: frozenset[str]  # rules said to be kept just before: only the food itself counts


@lru_cache(maxsize=16384)
def _read(text: str, whole: bool, label: bool = False) -> tuple[tuple[_Part, ...], str]:
    """A text's parts, and what it says it may have traces of. ``label``: an ingredient
    text, where "uden" is about its own word and never about what else is listed."""
    low = clean(text)
    traces = ""
    if found := _TRACES.search(low):
        low, traces = low[: found.start()], low[found.end() :]
    # "Fiskesauce-fri marinade" is without it, as "nødde-fri" is.
    low = _FREE_OF.sub(lambda m: m[0] if _CLAIM_WORDS.search(m[0]) else f"uden {m[1]}", low)
    low = _FREE_WORD.sub(_free_word, low)  # "rejefri" as "reje-fri"
    without: set[str] = set()
    at: int | None = None
    while found := _WITHOUT.search(low):
        rest = low[found.end() :]
        first = re.match(r"[a-zæøå]+", rest)
        if first is None:
            low = low[: found.start()] + " " + rest
            continue
        end, names = first.end(), [first[0]]
        chain, place = list(names), end
        while more := _MORE.match(rest, place):
            if more[2] not in NAME_OF:
                break
            chain.append(more[2])
            place = more.end()
            if more[1] != ",":  # "uden mælk, gluten og æg": a whole list of them
                names, end = chain, place
        for name in names if not label else ():
            without |= NAME_OF.get(name, frozenset())
        at = found.start() if at is None else at
        low = low[: found.start()] + " , " + rest[end:]
    claims: set[str] = set()
    if whole and not _MAYBE_CLAIM.search(low):
        for words, rules in _CLAIMS:
            if re.search(rf"\b(?:{words})\b", low):
                claims |= rules
    parts: list[_Part] = []
    start = 0
    for piece in [*_BREAK.finditer(low), None]:
        stop = piece.start() if piece else len(low)
        part, begin = _FOR.sub("", low[start:stop]), start
        start = piece.end() if piece else stop
        found_words = tuple(_TOKEN.findall(part))
        if not found_words:
            continue
        said: set[str] = set()
        for pattern, rules in _CLAIMS:
            if re.search(rf"\b(?:{pattern})\b", part):
                said |= rules
        if (
            said
            and parts
            and not _MAYBE_CLAIM.search(part)
            and not _TOKEN.findall(_CLAIM_WORDS.sub(" ", part))
        ):
            # "Ost (vegansk)": about what came before.
            parts[-1] = _Part(parts[-1].words, parts[-1].free | said, parts[-1].plain)
            continue
        after = at is not None and begin >= at
        parts.append(
            _Part(
                found_words,
                frozenset(said | claims | (set() if after else without)),
                frozenset(without if after else ()),
            )
        )
    return tuple(parts), traces


def _in_part(part: _Part, rule: str, own: bool) -> tuple[str, str]:
    food = _food(rule)
    words = list(part.words)

    def at(listed: _Words) -> set[int]:
        return {n for a, b in listed.spans(words) for n in range(a, b)}

    def first(listed: _Words) -> str:
        return next(
            (" ".join(words[a:b]) for a, b in listed.spans(words) if not looks & set(range(a, b))),
            "",
        )

    looks = at(food.no)

    if rule in part.free:
        return NOTHING, ""
    if word := first(food.is_):
        return HAS, word
    if own or rule in part.plain:
        return NOTHING, ""
    no = looks
    most = food.most.spans(words)
    looks = no | at(food.most)
    if (word := first(food.has)) or (word := _misspelt(food, words, no)):
        return HAS, word
    looks = set() if most else no | at(_ONLY_SOUNDS)
    if word := first(food.most if most else food.may):
        return MAY, word
    return NOTHING, ""


def _misspelt(food: _Food, words: list[str], no: set[int]) -> str:
    """A word nobody's list knows that is one of what has it but for a letter."""
    return next(
        (
            word
            for n, word in enumerate(words)
            if n not in no and not _known(word) and (food.is_.nearly(word) or food.has.nearly(word))
        ),
        "",
    )


@lru_cache(maxsize=16384)
def _known(word: str) -> bool:
    """Is a word one of the table's own, of any rule (then it isn't a misspelling)?"""
    return any(
        listed.single is not None and listed.single.fullmatch(word)
        for listed in (_ONLY_SOUNDS, *(w for rule in _TABLE for w in _food(rule)))
    )


# The department says what a short name doesn't: "SALT & PEBER STYKKE" is bread.
_SHELVES = (("brød", "gluten", HAS), ("ost m", "milk", HAS), ("mejeri", "milk", MAY))
_NO_DAIRY = re.compile(r"juice|saft|æg|gær|margarin|soya|soja|plante|tofu|kokos|dej")
# A cheese is sold by its fat: "RIBERHUS 45+", "Mammen 30+ skiver".
_CHEESE = re.compile(r"(?<![\d,.])[1-6]\d ?\+(?! ?(?:år|mdr|måneder|stk|pers))")


@lru_cache(maxsize=65536)
def judge(
    text: str, rule: str, *, product: bool = False, shelf: str = "", own: bool = False
) -> tuple[str, str]:
    """Has a thing what a rule is about in it: (``has``, ``may`` or ``""``, the word that
    says so). ``product``: a shop's label, where "glutenfri" is about all of it; ``shelf``:
    its department; ``own``: only the food itself counts, not what is made with it."""
    if rule not in _TABLE and rule not in _OF:
        return NOTHING, ""
    parts, traces = _read(text, product)
    best = (NOTHING, "")
    words = [word for part in parts if rule not in part.free for word in part.words]
    if not own and rule in _TABLE and (word := _food(rule).has.together(words)):
        return HAS, word
    for one in _OF.get(rule, (rule,)):
        for part in parts:
            if rule in part.free:
                continue
            level, word = _in_part(part, one, own)
            if level == HAS:
                return HAS, word
            if level and not best[0]:
                best = (level, word)
        if traces and not best[0]:
            for part in _read(traces, False)[0]:
                level, word = _in_part(part, one, True)
                if level:
                    best = (MAY, word)
        if (
            one == "milk"
            and product
            and (fat := _CHEESE.search(clean(text)))
            and not any({one, rule} & (p.free | p.plain) for p in parts)
        ):
            return HAS, fat[0]
        if shelf and product and not any({one, rule} & (p.free | p.plain) for p in parts):
            for start, about, level in _SHELVES:
                if about != one or not shelf.lower().startswith(start):
                    continue
                if level == HAS:
                    return HAS, shelf.lower()
                if not best[0] and not _NO_DAIRY.search(clean(text)):
                    best = (level, shelf.lower())
    return best


def finds(text: str, rule: str) -> list[str]:
    """Every word of a text that says it has what a rule is about, read as :func:`judge`
    reads a name ("vend med fløden og drys med parmesan": both). ``judge`` tells the first."""
    found: list[str] = []
    for part in _read(text, False)[0]:
        if rule in part.free:
            continue
        for one in _OF.get(rule, (rule,)):
            level, word = _in_part(part, one, False)
            if level == HAS:
                found.append(word)
                break
    if not found and (said := judge(text, rule))[0] == HAS:
        found.append(said[1])  # what two words say together ("abrikoser, tørrede")
    return list(dict.fromkeys(found))


@lru_cache(maxsize=16384)
def says_without(text: str, rule: str) -> bool:
    """Does a name say it is made without what a rule is about ("nøddefri pesto", "vegansk
    ost", "pesto uden nødder")? Not what only sounds like it: that is :func:`denies`."""
    ones = {rule, *_OF.get(rule, ())}
    return any(ones & part.free for part in _read(text, True)[0])


@lru_cache(maxsize=32768)
def denies(text: str, rule: str) -> bool:
    """Does a product say it is without what a rule is about ("glutenfri"), or is it what
    only sounds like it ("havredrik" for milk)?"""
    ones = _OF.get(rule, (rule,))
    return any(
        rule in part.free
        or any(one in part.free or _food(one).no.spans(list(part.words)) for one in ones)
        for part in _read(text, True)[0]
    )


# ------------------------------------------------------------------ the shop's own text

# REMA writes a product's ingredients as HTML, with the allergens in bold and at the end what
# it may have traces of. Kept as text with the bold words between "**" and a line for each <br>.
_BOLD = re.compile(r"</?(?:b|strong)\b[^>]*>", re.IGNORECASE)
_LINE = re.compile(r"<(?:br|/p|/div|/li)\b[^>]*>", re.IGNORECASE)
_TAG = re.compile(r"<[^>]*>")
MAX_DECLARATION = 6000


def declaration_text(raw: object) -> str:
    """A product's ingredient text as it is kept here; empty when the shop gives none
    (fruit and vegetables have none) or something that can't be read."""
    if not isinstance(raw, str):
        return ""
    text = _TAG.sub("", _LINE.sub("\n", _BOLD.sub("**", html.unescape(raw)))).replace("\r", "")
    text = UNSEEN.sub("", text)
    lines = [" ".join(line.split()) for line in text.split("\n")]
    text = "\n".join(line for line in lines if line.replace("*", "").strip())
    if not re.search(r"[a-zæøå]{3}", text.lower()):
        return ""
    return text[:MAX_DECLARATION]


# In an ingredient text a thing is named by itself, so only the food counts; these rules have
# words of their own there. Wine in a sauce is under the limit when no sulphite is named.
_IN_LABELS = {
    "sulphites": _Words(
        "sulfit* *sulfit* sulphite* svovldioxid* *disulfit* e220 e221 e222 e223 e224 e226 e227 e228"
    ),
}
# The sugar that is made of wheat has none of it left: the one wheat no law asks to be named.
_WHEAT_SUGAR = re.compile(
    r"\b(?:glukose|dextrose|maltodextrin|fruktose|druesukker)[a-zæøå-]*\s*\(?\s*(?:(?:af|fra|på)\s+|:\s*)?hvede\b"
)
_NOT_IT = re.compile(
    r"\bsmør (?:af|fra) [a-zæøå]+|\b(?:mælkesyre|syrevækker|laktat|lactat)[a-zæøå]*|\bægte\b"
)


# The law marks an allergen in bold, also inside a word: "<b>østers</b>ekstrakt".
_BOLD_IN_WORD = re.compile(r"(\w*)\*\*([^*]+?)\*\*(\w*)")
# "E 220", "E-220" and "E220" are the same number.
_E_NUMBER = re.compile(r"\be[\s-]?(\d{3}[a-z]?)\b")
# A text that only sends the reader elsewhere says nothing of what is in it.
_PLACEHOLDER = re.compile(
    r"\b(?:se|læs|find|fremgår)\b[^.;]{0,40}\b(?:emballage\w*|pakning\w*|etiket\w*|ingrediens\w*|varen)"
    r"|\b(?:kommer snart|ikke tilgængelig|ingen oplysninger|mangler|opdateres)\b"
)
# What an ingredient text is made of besides food: these are words of a list too.
_LIST_WORDS = frozenset(
    fold(
        "vand salt sukker emulgator emulgatorer stabilisator stabilisatorer konserveringsmiddel konserveringsmidler"
        " fortykningsmiddel fortykningsmidler antioxidant antioxidanter surhedsregulerende surhedsregulator aroma"
        " aromaer naturlig farve farvestof ekstrakt gær olie fedt stivelse krydderier krydderi syre"
    ).split()
)


def _bold_apart(text: str) -> str:
    """Each bold run that is part of a word is also a word of its own: "**smør**fedt" is
    read as "smørfedt smør"."""

    def apart(found: re.Match[str]) -> str:
        whole = f"{found[1]}{found[2]}{found[3]}"
        return f"{whole} {found[2]}" if found[1] or found[3] else found[2]

    return _BOLD_IN_WORD.sub(apart, text)


def _is_list(main: str) -> bool:
    """Does a text name what is in the thing, or does it only stand where a list would?"""
    found = _TOKEN.findall(main)
    known = [
        w
        for w in found
        if w in _LIST_WORDS or re.fullmatch(r"e\d{3}[a-z]?", w) or _known(w) or food_word(w)
    ]
    if _PLACEHOLDER.search(main):
        return len(known) >= 2 and "," in main
    return bool(known)


@lru_cache(maxsize=4096)
def _sides(text: str) -> tuple[str, str]:
    """An ingredient text's (ingredients, what it may have traces of)."""
    low = clean(_bold_apart(text).replace("**", "").replace("\n", " ; "))
    low = _E_NUMBER.sub(r"e\1", low)
    low = _NOT_IT.sub(" ", _WHEAT_SUGAR.sub("glukose", low))
    main, traces = "", ""
    while found := _TRACES.search(low):
        main += " " + low[: found.start()]
        rest = low[found.end() :]
        stop = re.search(r"\.(?:\s|$)|;", rest)
        traces += " , " + (rest[: stop.start()] if stop else rest)
        low = rest[stop.end() :] if stop else ""
    return f"{main} {low}", traces


@lru_cache(maxsize=32768)
def judge_declaration(text: str, rule: str, *, whole: bool = True) -> tuple[str, str] | None:
    """What the shop's own ingredient text says: it is in it, it may be, or it isn't named
    (then it isn't in it, by the shop). None when there is no whole text to go by (cut off,
    or no list at all: "Se ingredienslisten på emballagen"), or the rule isn't about an
    ingredient (how strong a thing is). ``whole=False``: a piece of a text, for the panel."""
    if not text or rule == "spicy" or text.rstrip("* ").endswith(("...", "…")):
        return None
    main, traces = _sides(text)
    if whole and not _is_list(main):
        return None

    def named(side: str) -> str:
        for one in _OF.get(rule, (rule,)):
            listed, no = _IN_LABELS.get(one) or _food(one).is_, _food(one).no
            for part in _read(side, False, True)[0]:
                if rule in part.free or one in part.free:
                    continue
                words = list(part.words)
                looks = {n for a, b in no.spans(words) for n in range(a, b)}
                for a, b in listed.spans(words):
                    if not looks & set(range(a, b)):
                        return " ".join(words[a:b])
        return ""

    if word := named(main):
        return HAS, word
    if word := named(traces):
        return MAY, word
    if rule in ("pork", "beef", "meat") and re.search(r"\bgelatine?\b", main):
        return (HAS if rule == "meat" else MAY), "gelatine"
    return NOTHING, ""


def label_parts(
    text: str, rules: Iterable[str], own: Iterable[str] = ()
) -> list[dict[str, object]]:
    """An ingredient text in pieces for the panel: {text, bold?, mine?}. ``mine``: a word
    that is one of the family's rules, or one of their ``own`` words."""
    rules, own = list(rules), [w.lower() for w in own if len(w) > 2]
    out: list[dict[str, object]] = []
    for number, piece in enumerate(text.split("**")):
        for bit in re.split(r"([,;()\n]|(?<=\w)\.\s)", piece):
            if not bit:
                continue
            words = clean(bit)
            mine = bool(_TOKEN.findall(words)) and (
                any((judge_declaration(bit, rule, whole=False) or ("", ""))[0] for rule in rules)
                or any(t.startswith(w) for t in _TOKEN.findall(words) for w in own)
            )
            entry: dict[str, object] = {"text": bit}
            if number % 2:
                entry["bold"] = True
            if mine:
                entry["mine"] = True
            if out and {**out[-1], "text": ""} == {**entry, "text": ""}:
                out[-1]["text"] = f"{out[-1]['text']}{bit}"
            else:
                out.append(entry)
    return out
